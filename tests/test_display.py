import unittest

from wifi_setup.display import Visibility


class VisibilityTest(unittest.TestCase):
    def test_saved_wifi_does_not_show_startup_window(self):
        screen = Visibility()
        self.assertFalse(screen.update({"connected": False, "hotspot": False}, 0))
        self.assertFalse(screen.update({"connected": True, "hotspot": False}, 2))

    def test_success_closes_window_before_hotspot_shuts_down(self):
        screen = Visibility()
        self.assertTrue(screen.update({"connected": False, "hotspot": True}, 0))
        self.assertTrue(screen.update({"connected": True, "hotspot": True}, 10))
        self.assertTrue(screen.update({"connected": True, "hotspot": True}, 14))
        self.assertFalse(screen.update({"connected": True, "hotspot": True}, 15))

    def test_setup_reopens_after_connection_is_lost(self):
        screen = Visibility()
        screen.update({"connected": False, "hotspot": True}, 0)
        screen.update({"connected": True, "hotspot": True}, 10)
        screen.update({"connected": True, "hotspot": False}, 16)
        self.assertFalse(screen.update({"connected": False, "hotspot": False}, 20))
        self.assertTrue(screen.update({"connected": False, "hotspot": True}, 50))
        self.assertTrue(screen.update({"connected": True, "hotspot": True}, 60))
        self.assertFalse(screen.update({"connected": True, "hotspot": True}, 65))

    def test_transient_status_failure_keeps_current_visibility(self):
        screen = Visibility()
        self.assertFalse(screen.update(None, 0))
        self.assertTrue(screen.update({"connected": False, "hotspot": True}, 10))
        self.assertTrue(screen.update(None, 11))


if __name__ == "__main__":
    unittest.main()
