"""A small, non-interactive Wi-Fi status badge for the attached display."""
from __future__ import annotations

import fcntl
import os
from pathlib import Path
import signal
import threading
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from display import fetch_status


class NetworkBadge(Gtk.Window):
    def __init__(self):
        super().__init__(title="Orange Pi Network Status")
        self.set_name("network-badge")
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        self.stick()
        self.set_border_width(0)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        box.set_margin_start(11)
        box.set_margin_end(11)
        box.set_margin_top(7)
        box.set_margin_bottom(7)
        self.dot = Gtk.Label(label="●")
        self.dot.set_name("network-dot")
        self.label = Gtk.Label(label="Wi-Fi · checking…")
        self.label.set_ellipsize(Pango.EllipsizeMode.END)
        self.label.set_max_width_chars(25)
        box.pack_start(self.dot, False, False, 0)
        box.pack_start(self.label, False, False, 0)
        self.add(box)
        css = Gtk.CssProvider()
        css.load_from_data(b"""
            #network-badge { background-color: #1c2922; border: 1px solid #52624b; border-radius: 9px; }
            #network-badge label { color: #e5edde; font-family: Sans; font-size: 12px; font-weight: 600; }
            #network-badge #network-dot { color: #a8d68b; font-size: 11px; }
            #network-badge.offline { background-color: #30291c; border-color: #75613d; }
            #network-badge.offline #network-dot { color: #f2ba66; }
        """)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.connect("size-allocate", lambda *_: self.reposition())
        self.connect("realize", self.on_realize)
        self.get_screen().connect("monitors-changed", lambda *_: self.reposition())
        self.get_screen().connect("size-changed", lambda *_: self.reposition())
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.stop = threading.Event()
        self.show_all()
        # Recheck position when desktop panels change their reserved work area.
        GLib.timeout_add_seconds(5, self.reposition)
        threading.Thread(target=self.poll, daemon=True).start()

    def on_realize(self, *_):
        # The indicator never steals keyboard focus or intercepts pointer input.
        self.get_window().set_pass_through(True)
        self.reposition()

    def reposition(self):
        display = self.get_display()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is not None:
            area = monitor.get_workarea()
            width, _ = self.get_size()
            self.move(max(area.x, area.x + area.width - width - 8), area.y + 8)
        return True

    def poll(self):
        while not self.stop.is_set():
            state = fetch_status(self.opener)
            GLib.idle_add(self.update_status, state)
            self.stop.wait(3)

    def update_status(self, state):
        connected = bool(state and state.get("connected"))
        context = self.get_style_context()
        if connected:
            context.remove_class("offline")
            name = str(state.get("network") or "Connected")
            self.label.set_text("Wi-Fi · " + name)
        else:
            context.add_class("offline")
            text = "Checking…" if state is None else "Connecting…" if state.get("busy") else "Setup available" if state.get("hotspot") else "Disconnected"
            self.label.set_text("Wi-Fi · " + text)
        self.reposition()
        return False


def main():
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    with (runtime / "orangepi-network-badge.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        badge = NetworkBadge()
        def quit_app(*_):
            badge.stop.set()
            Gtk.main_quit()
            return False
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, quit_app)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, quit_app)
        Gtk.main()


if __name__ == "__main__":
    main()
