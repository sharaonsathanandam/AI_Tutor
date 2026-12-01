"""Local, offline Wi-Fi provisioning through NetworkManager (stdlib only)."""
from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import uuid

LOG = logging.getLogger("orangepi-wifi")
ASSETS = Path(__file__).with_name("static")
CONFIG = Path("/var/lib/orangepi-wifi/config.json")
PROFILES = Path("/etc/NetworkManager/system-connections")
ADDRESS = "10.42.0.1"
SUBNET = ipaddress.ip_network("10.42.0.0/24")
ENV = {**os.environ, "LC_ALL": "C", "NM_CLI_COLOR": "never"}


def run(*args: str, timeout: int = 20, check: bool = True, input: str | None = None):
    result = subprocess.run(args, input=input, text=True, capture_output=True,
                            timeout=timeout, env=ENV)
    if check and result.returncode:
        # Never include command arguments or output in errors: profiles contain secrets.
        raise RuntimeError(f"{Path(args[0]).name} failed (exit {result.returncode})")
    return result


def nm(*args: str, timeout: int = 20, check: bool = True):
    return run("/usr/bin/nmcli", "--colors", "no", *args, timeout=timeout, check=check)


def split_terse(line: str) -> list[str]:
    fields, current, escaped = [], [], False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    if escaped:
        current.append("\\")
    return fields + ["".join(current)]


def key_value(value: str) -> str:
    return (value.replace("\\", "\\\\").replace("\n", "\\n")
            .replace("\r", "\\r").replace("\t", "\\t").replace(" ", "\\s"))


def atomic_private(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + secrets.token_hex(6))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def validate_credentials(data: dict) -> tuple[str, str, str, bool]:
    ssid, password = data.get("ssid"), data.get("password", "")
    security, hidden = data.get("security", "wpa-psk"), data.get("hidden", False)
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8")) <= 32:
        raise ValueError("Network name must contain 1–32 bytes.")
    if any(ord(char) < 32 or ord(char) == 127 for char in ssid):
        raise ValueError("Network names with control characters are not supported.")
    if security not in ("wpa-psk", "sae", "open") or type(hidden) is not bool:
        raise ValueError("Choose WPA/WPA2, WPA3, or an open network.")
    if not isinstance(password, str) or any(ord(c) < 32 or ord(c) == 127 for c in password):
        raise ValueError("Enter a valid Wi-Fi password.")
    if security != "open":
        size = len(password.encode("utf-8"))
        raw_psk = security == "wpa-psk" and re.fullmatch(r"[0-9a-fA-F]{64}", password)
        if not (8 <= size <= 63 or raw_psk):
            raise ValueError("Wi-Fi password must be 8–63 bytes (or a 64-digit WPA2 hex key).")
    return ssid, password if security != "open" else "", security, hidden


def connection_text(identifier: str, ssid: str, password: str, security: str,
                    interface: str, *, hotspot: bool = False, hidden: bool = False) -> str:
    # Byte-list SSIDs avoid ambiguity with semicolons, backslashes, and keyfile syntax.
    encoded_ssid = ";".join(str(byte) for byte in ssid.encode("utf-8")) + ";"
    result = (f"[connection]\nid=opi-{'setup' if hotspot else 'wifi'}-{identifier}\n"
              f"uuid={identifier}\ntype=wifi\ninterface-name={interface}\n"
              "autoconnect=false\nautoconnect-priority=100\n\n[wifi]\n"
              f"ssid={encoded_ssid}\nmode={'ap' if hotspot else 'infrastructure'}\n"
              f"hidden={'true' if hidden else 'false'}\n")
    if hotspot:
        result += "band=bg\nchannel=6\nap-isolation=1\n"
    if security != "open":
        result += f"\n[wifi-security]\nkey-mgmt={security}\npsk={key_value(password)}\n"
        if hotspot:
            result += "proto=rsn;\npairwise=ccmp;\ngroup=ccmp;\n"
    if hotspot:
        result += f"\n[ipv4]\nmethod=manual\naddress1={ADDRESS}/24\nnever-default=true\n\n[ipv6]\nmethod=disabled\n"
    else:
        result += "\n[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n"
    return result


def load_config() -> dict:
    if CONFIG.exists():
        return json.loads(CONFIG.read_text())
    mac = Path("/sys/class/net/wlan0/address").read_text().strip().replace(":", "")
    config = {"ssid": "OrangePi-Setup-" + mac[-4:].upper(),
              "password": "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789") for _ in range(16)),
              "uuid": str(uuid.uuid4()), "station": "wlan0", "ap": "opisetup"}
    atomic_private(CONFIG, json.dumps(config, indent=2) + "\n")
    return config


class Manager:
    def __init__(self, config: dict):
        self.config = config
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        self.operation = threading.Lock()
        self.stop = threading.Event()
        self.state = {"phase": "starting", "message": "Checking saved Wi-Fi networks…",
                      "network": "", "ip": "", "connected": False, "hotspot": False,
                      "busy": False, "networks": [], "scan_time": 0}
        self.http = None
        self.dhcp = None
        self.connected_since = None
        self.disconnected_since = time.monotonic()
        self.last_scan = 0
        self.qr = {}
        for name, text in (("join", f"WIFI:T:WPA;S:{config['ssid']};P:{config['password']};;"),
                           ("page", f"http://{ADDRESS}/")):
            self.qr[name] = subprocess.run(["/usr/bin/qrencode", "-t", "PNG", "-o", "-", "-s", "6", "-m", "2"],
                                            input=text.encode(), capture_output=True, check=True).stdout

    def update(self, **changes):
        with self.lock:
            self.state.update(changes)

    def snapshot(self, display=False):
        with self.lock:
            result = {**self.state, "setup_ssid": self.config["ssid"], "url": f"http://{ADDRESS}/"}
            if display:
                result["setup_password"] = self.config["password"]
            else:
                result["token"] = self.token
            return result

    def station(self):
        output = nm("-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION,GENERAL.CON-UUID,IP4.ADDRESS",
                    "device", "show", self.config["station"]).stdout
        values = {}
        for line in output.splitlines():
            parts = split_terse(line)
            if len(parts) >= 2:
                values[parts[0]] = parts[1]
        connected = values.get("GENERAL.STATE", "").startswith("100")
        ip = values.get("IP4.ADDRESS[1]", "").split("/")[0]
        identifier = values.get("GENERAL.CON-UUID", "")
        name = ""
        if connected and identifier and identifier != "--":
            name = nm("-g", "802-11-wireless.ssid", "connection", "show", "uuid", identifier).stdout.strip()
        return connected and bool(ip), name, ip, identifier

    def scan(self):
        # wlan0 stays a station while the separate AP serves the phone.
        result = nm("-t", "-f", "SSID,SECURITY,SIGNAL", "device", "wifi", "list",
                    "ifname", self.config["station"], "--rescan", "yes", timeout=30)
        found = {}
        for line in result.stdout.splitlines():
            fields = split_terse(line)
            if len(fields) != 3:
                continue
            ssid, flags, strength = fields
            if not ssid or ssid == self.config["ssid"]:
                continue
            security = "enterprise" if "802.1X" in flags else (
                "wpa-psk" if "WPA2" in flags or "WPA1" in flags else
                "sae" if "WPA3" in flags else "open" if not flags or flags == "--" else "unsupported")
            try:
                strength = int(strength)
            except ValueError:
                continue
            item = {"ssid": ssid, "security": security, "label": flags or "Open", "signal": strength}
            if ssid not in found or strength > found[ssid]["signal"]:
                found[ssid] = item
        self.update(networks=sorted(found.values(), key=lambda item: (-item["signal"], item["ssid"])),
                    scan_time=int(time.time()))
        self.last_scan = time.monotonic()

    def start_hotspot(self):
        if self.http:
            return
        if not Path(f"/sys/class/net/{self.config['ap']}").exists():
            run("/usr/sbin/iw", "dev", self.config["station"], "interface", "add", self.config["ap"], "type", "__ap")
        nm("radio", "wifi", "on")
        nm("device", "set", self.config["ap"], "managed", "yes")
        path = PROFILES / f"opi-setup-{self.config['uuid']}.nmconnection"
        atomic_private(path, connection_text(self.config["uuid"], self.config["ssid"],
                       self.config["password"], "wpa-psk", self.config["ap"], hotspot=True))
        nm("connection", "load", str(path))
        nm("--wait", "25", "connection", "up", "uuid", self.config["uuid"], timeout=30)
        try:
            # DHCP only; the board already runs a DNS server on port 53.
            self.dhcp = subprocess.Popen([
                "/usr/sbin/dnsmasq", "--keep-in-foreground", "--conf-file=/dev/null", "--port=0",
                "--user=root", "--bind-dynamic", "--interface=" + self.config["ap"],
                "--except-interface=lo", "--dhcp-authoritative",
                "--dhcp-range=10.42.0.20,10.42.0.200,255.255.255.0,1h",
                "--dhcp-option=3," + ADDRESS, "--dhcp-option=6," + ADDRESS,
                "--dhcp-leasefile=/run/orangepi-wifi/leases", "--pid-file=/run/orangepi-wifi/dnsmasq.pid",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.5)
            if self.dhcp.poll() is not None:
                raise RuntimeError("Setup DHCP server could not start")
            self.http = make_server(ADDRESS, 80, self, display=False)
            self.update(hotspot=True, phase="setup", message="Join the setup Wi-Fi from your phone.")
            LOG.info("Setup hotspot is ready")
        except Exception:
            self.stop_hotspot()
            raise

    def stop_hotspot(self):
        if self.http:
            self.http.shutdown()
            self.http.server_close()
            self.http = None
        if self.dhcp:
            self.dhcp.terminate()
            try:
                self.dhcp.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.dhcp.kill()
                self.dhcp.wait()
            self.dhcp = None
        nm("--wait", "10", "connection", "down", "uuid", self.config["uuid"], check=False)
        self.update(hotspot=False)

    def connect(self, data):
        credentials = validate_credentials(data)
        if not self.operation.acquire(blocking=False):
            raise ValueError("A network operation is already in progress. Please wait.")
        self.update(busy=True, phase="connecting", message="Connecting… This can take up to 90 seconds.")
        threading.Thread(target=self._connect, args=credentials, daemon=True).start()

    def _connect(self, ssid, password, security, hidden):
        identifier = str(uuid.uuid4())
        path = PROFILES / f"opi-wifi-{identifier}.nmconnection"
        success = False
        previous = ""
        try:
            previous = self.station()[3]
            atomic_private(path, connection_text(identifier, ssid, password, security, self.config["station"], hidden=hidden))
            password = ""
            nm("connection", "load", str(path))
            # Allows time to leave this page and enable a hotspot on the same phone.
            time.sleep(3)
            nm("--wait", "80", "connection", "up", "uuid", identifier,
               "ifname", self.config["station"], timeout=85)
            connected, name, ip, current = self.station()
            if not connected or current != identifier:
                raise RuntimeError("Wi-Fi did not receive an IPv4 address")
            nm("connection", "modify", "uuid", identifier, "connection.autoconnect", "yes")
            success = True
            self.connected_since = time.monotonic()
            self.update(phase="connected", connected=True, network=name, ip=ip,
                        message="Wi-Fi connected and saved. The setup hotspot closes in 60 seconds.")
            LOG.info("Wi-Fi connection succeeded")
        except Exception as error:
            LOG.warning("Wi-Fi connection unsuccessful (%s)", type(error).__name__)
            self.update(phase="error", message="Could not connect. Check the network name, password, signal, and security type, then try again.")
        finally:
            try:
                if not success:
                    nm("--wait", "5", "connection", "down", "uuid", identifier, check=False)
                    nm("connection", "delete", "uuid", identifier, check=False)
                    path.unlink(missing_ok=True)
                    if previous and previous != "--":
                        nm("--wait", "0", "connection", "up", "uuid", previous, check=False)
            except Exception:
                LOG.warning("Failed candidate cleanup will require a later check")
            finally:
                self.update(busy=False)
                self.operation.release()

    def request_scan(self):
        if not self.operation.acquire(blocking=False):
            raise ValueError("A network operation is already in progress. Please wait.")
        def worker():
            try:
                self.scan()
            except Exception:
                LOG.warning("Wi-Fi scan failed; keeping the previous scan")
            finally:
                self.operation.release()
        threading.Thread(target=worker, daemon=True).start()

    def monitor(self):
        while not self.stop.is_set():
            try:
                connected, name, ip, _ = self.station()
                self.update(connected=connected, network=name, ip=ip)
                if self.operation.acquire(blocking=False):
                    try:
                        now = time.monotonic()
                        if connected:
                            self.disconnected_since = None
                            self.connected_since = self.connected_since or now
                            if self.http and now - self.connected_since > 60:
                                self.stop_hotspot()
                            if self.state["phase"] != "error":
                                self.update(phase="connected", message="Wi-Fi connected. Ready to use.")
                        else:
                            self.connected_since = None
                            self.disconnected_since = self.disconnected_since or now
                            if now - self.disconnected_since > 25:
                                self.start_hotspot()
                        if self.http and self.dhcp.poll() is not None:
                            self.stop_hotspot()
                            raise RuntimeError("DHCP stopped unexpectedly")
                        if self.http and now - self.last_scan > 30:
                            self.scan()
                    finally:
                        self.operation.release()
            except Exception as error:
                LOG.warning("Network check will retry (%s)", type(error).__name__)
                self.update(message="Retrying Wi-Fi setup. Please wait…")
            self.stop.wait(4)


def make_server(host, port, manager, *, display):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OrangePiWiFi"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *args):
            pass  # Never log request bodies, Wi-Fi passwords, or URLs.

        def allowed(self):
            if display:
                return self.client_address[0] == "127.0.0.1" and self.headers.get("Host") in ("127.0.0.1:8090", "localhost:8090")
            try:
                return ipaddress.ip_address(self.client_address[0]) in SUBNET and self.headers.get("Host") in (ADDRESS, ADDRESS + ":80")
            except ValueError:
                return False

        def reply(self, status, data, content_type="application/json; charset=utf-8"):
            if isinstance(data, dict):
                data = json.dumps(data).encode()
            if isinstance(data, str):
                data = data.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, {"error": "Connect to the device's setup Wi-Fi to use this page."})
            path = urlsplit(self.path).path
            if path == "/api/status":
                return self.reply(200, manager.snapshot(display=display))
            if display and path in ("/qr/join.png", "/qr/page.png"):
                return self.reply(200, manager.qr["join" if "join" in path else "page"], "image/png")
            routes = {"/": ("display.html" if display else "index.html", "text/html; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/app.js": ("display.js" if display else "app.js", "text/javascript; charset=utf-8")}
            if path not in routes:
                return self.reply(404, {"error": "Page not found"})
            filename, content_type = routes[path]
            return self.reply(200, (ASSETS / filename).read_bytes(), content_type)

        def do_POST(self):
            if display or not self.allowed():
                return self.reply(403, {"error": "Setup is available only through the setup Wi-Fi."})
            if self.headers.get("Origin") not in (f"http://{ADDRESS}", f"http://{ADDRESS}:80"):
                return self.reply(403, {"error": "Invalid page origin."})
            if not secrets.compare_digest(self.headers.get("X-Setup-Token", ""), manager.token):
                return self.reply(403, {"error": "Reload the page and try again."})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.reply(415, {"error": "JSON required."})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096 or self.headers.get("Transfer-Encoding"):
                    return self.reply(413, {"error": "Request is too large or empty."})
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object.")
                if self.path == "/api/connect":
                    manager.connect(data)
                elif self.path == "/api/scan":
                    manager.request_scan()
                else:
                    return self.reply(404, {"error": "Unknown action."})
                return self.reply(202, {"accepted": True})
            except (ValueError, UnicodeError) as error:
                return self.reply(400, {"error": str(error)})
            except (socket.timeout, OSError):
                return self.reply(408, {"error": "Request timed out. Please retry."})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    os.umask(0o077)
    config = load_config()
    if args.init:
        print("Created private setup configuration for " + config["ssid"])
        return
    Path("/run/orangepi-wifi").mkdir(exist_ok=True)
    manager = Manager(config)
    display = make_server("127.0.0.1", 8090, manager, display=True)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: manager.stop.set())
    try:
        manager.monitor()
    finally:
        manager.stop_hotspot()
        display.shutdown()
        display.server_close()


if __name__ == "__main__":
    main()
