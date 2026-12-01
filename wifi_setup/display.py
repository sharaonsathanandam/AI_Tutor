"""Show setup instructions only while the user needs to configure Wi-Fi."""
from __future__ import annotations

import fcntl
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8090/"
LOG = logging.getLogger("orangepi-wifi-display")


def setup_allowed(runtime):
    """An offline tutor remains usable without Wi-Fi; setup is requested by voice."""
    if not Path("/etc/systemd/system/orangepi-tutor.service.d/offline.conf").exists():
        return True
    try:
        return float((runtime / "orangepi-tutor-wifi-request").read_text()) > time.time()
    except (OSError, ValueError):
        return False


class Visibility:
    """Avoid startup popups; briefly acknowledge success before returning to the desktop."""

    def __init__(self, success_seconds=5):
        self.visible = False
        self.connected_since = None
        self.success_seconds = success_seconds

    def update(self, state, now):
        if state is None:
            return self.visible
        if state.get("connected"):
            if self.visible:
                if self.connected_since is None:
                    self.connected_since = now
                if now - self.connected_since >= self.success_seconds:
                    self.visible = False
        else:
            self.connected_since = None
            self.visible = bool(state.get("hotspot"))
        return self.visible


def fetch_status(opener):
    try:
        with opener.open(URL + "api/status", timeout=3) as response:
            state = json.load(response)
            return state if isinstance(state, dict) else None
    except (OSError, ValueError, urllib.error.URLError):
        return None


def close_browser(browser):
    if browser is None or browser.poll() is not None:
        return
    try:
        os.killpg(browser.pid, signal.SIGTERM)
        try:
            browser.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(browser.pid, signal.SIGKILL)
            browser.wait(timeout=3)
    except ProcessLookupError:
        pass


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    with (runtime / "orangepi-wifi-display.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        stop = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
        visibility = Visibility()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        browser = None
        try:
            while not stop.is_set():
                visible = visibility.update(fetch_status(opener), time.monotonic())
                visible = visible and setup_allowed(runtime)
                if browser is not None and browser.poll() is not None:
                    browser = None
                if visible and browser is None:
                    browser = subprocess.Popen([
                        "/usr/bin/chromium", "--app=" + URL, "--start-fullscreen",
                        "--no-first-run", "--no-default-browser-check",
                        "--disable-session-crashed-bubble", "--disable-gpu",
                        "--user-data-dir=" + str(Path.home() / ".config/orangepi-wifi-browser"),
                    ], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    LOG.info("Showing Wi-Fi setup instructions")
                elif not visible and browser is not None:
                    close_browser(browser)
                    browser = None
                    LOG.info("Hiding Wi-Fi setup screen")
                stop.wait(1)
        finally:
            close_browser(browser)


if __name__ == "__main__":
    main()
