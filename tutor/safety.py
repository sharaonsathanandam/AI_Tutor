"""Explicit cost gate. Demo mode never reads the API key or creates a client."""
from dataclasses import dataclass
from pathlib import Path
import sys


class LiveDisabled(RuntimeError):
    pass


@dataclass(frozen=True)
class LivePermission:
    requested: bool = False
    allow_billable_api: bool = False
    model: str = ""
    max_session_seconds: int = 120

    def require(self):
        if not (self.requested and self.allow_billable_api):
            raise LiveDisabled("Google Live is disabled. No API request was made.")
        if not self.model or not (self.max_session_seconds == 0 or 10 <= self.max_session_seconds <= 3600):
            raise LiveDisabled("An explicit model and a 10–3600 second limit (or 0 for no time limit) are required.")


def read_api_key(permission: LivePermission, path: Path) -> str:
    permission.require()  # Must run before opening the credentials file.
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and key.strip() == "api_key":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].rstrip()
            if value:
                return value
    raise LiveDisabled("The credentials file does not contain api_key.")


def install_offline_network_guard():
    """Permit only loopback and Unix sockets (local status/audio) in this process."""
    allowed = {"127.0.0.1", "::1", "localhost"}
    def audit(event, args):
        if event == "socket.getaddrinfo" and args[0] not in allowed:
            raise LiveDisabled("Offline mode blocks external network access.")
        if event in ("socket.connect", "socket.sendto"):
            address = args[-1]
            if isinstance(address, tuple) and address[0] not in allowed:
                raise LiveDisabled("Offline mode blocks external network access.")
    sys.addaudithook(audit)
