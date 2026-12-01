import http.client
import ipaddress
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from wifi_setup import app


def manager_stub():
    manager = object.__new__(app.Manager)
    manager.config = {"station": "wlan0", "ssid": "OrangePi-Setup-Test", "password": "setup-secret"}
    manager.token = "test-token"
    manager.lock = threading.RLock()
    manager.operation = threading.Lock()
    manager.state = {"busy": False, "connected": False, "phase": "setup", "networks": []}
    manager.connected_since = None
    return manager


class CredentialsTest(unittest.TestCase):
    def test_ssid_uses_utf8_byte_limit(self):
        for ssid in ("", "é" * 17, "bad\nname", "bad\x00name"):
            with self.subTest(ssid=ssid), self.assertRaises(ValueError):
                app.validate_credentials({"ssid": ssid, "password": "good-password"})
        self.assertEqual(app.validate_credentials({"ssid": "é" * 16, "password": "good-password"})[0], "é" * 16)

    def test_password_and_security_validation(self):
        for data in ({"ssid":"test", "password":"short"}, {"ssid":"test", "password":"x"*64},
                     {"ssid":"test", "password":"12345678\n"}, {"ssid":"test", "security":"wpa-eap"},
                     {"ssid":"test", "password":"12345678", "hidden":"yes"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                app.validate_credentials(data)
        self.assertEqual(app.validate_credentials({"ssid":"test", "password":"a"*64})[1], "a"*64)
        self.assertEqual(app.validate_credentials({"ssid":"test", "security":"open", "password":"discard"})[1], "")

    def test_keyfile_cannot_inject_sections(self):
        password = ' a;\\"$`[] password '
        output = app.connection_text("uuid", "a;\\b", password, "wpa-psk", "wlan0")
        self.assertIn("ssid=97;59;92;98;\n", output)
        self.assertIn(r'psk=\sa;\\"$`[]\spassword\s', output)
        self.assertIn("autoconnect=false", output)
        self.assertNotIn(password, output)

    def test_atomic_private_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile"
            app.atomic_private(path, "secret")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            app.atomic_private(path, "replacement")
            self.assertEqual(path.read_text(), "replacement")
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_nmcli_escaped_network_names(self):
        self.assertEqual(app.split_terse(r"Cafe\: guest\\wifi:WPA2:85"), ["Cafe: guest\\wifi", "WPA2", "85"])


class ConnectionTest(unittest.TestCase):
    def test_failed_connection_discards_candidate_and_restores_previous(self):
        manager = manager_stub()
        manager.operation.acquire()
        manager.station = Mock(return_value=(True, "Existing", "192.168.1.10", "previous-id"))
        calls = []
        def nm(*args, **kwargs):
            calls.append(args)
            if args[:2] == ("--wait", "80"):
                raise RuntimeError("test failure")
            return Mock(stdout="", returncode=0)
        with tempfile.TemporaryDirectory() as directory, patch.object(app, "PROFILES", Path(directory)), patch.object(app, "nm", side_effect=nm), patch.object(app.time, "sleep"):
            manager._connect("test", "private-passphrase", "wpa-psk", False)
            self.assertEqual(list(Path(directory).iterdir()), [])
        self.assertEqual(manager.state["phase"], "error")
        self.assertFalse(manager.operation.locked())
        self.assertFalse(manager.state["busy"])
        self.assertIn(("--wait", "0", "connection", "up", "uuid", "previous-id"), calls)
        self.assertNotIn("private-passphrase", repr(calls))

    def test_cleanup_failure_still_releases_operation(self):
        manager = manager_stub()
        manager.operation.acquire()
        manager.station = Mock(side_effect=RuntimeError("no NetworkManager"))
        with patch.object(app, "nm", side_effect=RuntimeError("no NetworkManager")):
            manager._connect("test", "private-passphrase", "wpa-psk", False)
        self.assertFalse(manager.operation.locked())
        self.assertFalse(manager.state["busy"])

    def test_existing_operation_cannot_be_overwritten(self):
        manager = manager_stub()
        manager.operation.acquire()
        with self.assertRaises(ValueError):
            manager.connect({"ssid":"test", "password":"private-passphrase"})
        manager.operation.release()

    def test_scan_collapses_duplicates_and_classifies_enterprise(self):
        manager = manager_stub()
        output = "Cafe\\: Network:WPA2:50\nCafe\\: Network:WPA2:80\nOffice:WPA2 802.1X:90\nOpen::30\n:WPA2:100\n"
        with patch.object(app, "nm", return_value=Mock(stdout=output)):
            manager.scan()
        self.assertEqual(len(manager.state["networks"]), 3)
        self.assertEqual(manager.state["networks"][0]["security"], "enterprise")
        self.assertEqual(manager.state["networks"][1]["ssid"], "Cafe: Network")
        self.assertEqual(manager.state["networks"][1]["signal"], 80)


class HttpTest(unittest.TestCase):
    def setUp(self):
        self.manager = manager_stub()
        self.manager.connect = Mock()
        self.manager.request_scan = Mock()
        self.address_patch = patch.object(app, "ADDRESS", "127.0.0.1")
        self.subnet_patch = patch.object(app, "SUBNET", ipaddress.ip_network("127.0.0.0/8"))
        self.address_patch.start()
        self.subnet_patch.start()
        self.server = app.make_server("127.0.0.1", 0, self.manager, display=False)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.address_patch.stop()
        self.subnet_patch.stop()

    def request(self, method="GET", path="/api/status", data=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        base = {"Host":"127.0.0.1", "Content-Type":"application/json", "Origin":"http://127.0.0.1", "X-Setup-Token":"test-token"}
        base.update(headers)
        connection.request(method, path, json.dumps(data) if data is not None else None, base)
        response = connection.getresponse()
        result = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return result

    def test_status_does_not_expose_hotspot_password(self):
        status, body, headers = self.request()
        self.assertEqual(status, 200)
        self.assertNotIn(b"setup-secret", body)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_external_origin_and_wrong_token_are_rejected(self):
        for headers in ({"Origin":"https://attacker.invalid"}, {"X-Setup-Token":"bad"}, {"Host":"attacker.invalid"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", "/api/connect", {"ssid":"x"}, **headers)[0], 403)
        self.manager.connect.assert_not_called()

    def test_valid_connect_is_dispatched(self):
        data = {"ssid":"home", "password":"test-password", "security":"wpa-psk"}
        self.assertEqual(self.request("POST", "/api/connect", data)[0], 202)
        self.manager.connect.assert_called_once_with(data)

    def test_path_traversal_and_invalid_content_are_rejected(self):
        self.assertEqual(self.request(path="/../../.env")[0], 404)
        self.assertEqual(self.request("POST", "/api/connect", {}, **{"Content-Type":"text/plain"})[0], 415)
        self.assertEqual(self.request("POST", "/api/connect", {"x":"z"*5000})[0], 413)


if __name__ == "__main__":
    unittest.main()
