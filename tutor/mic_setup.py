"""Recover the SF-560 capture source on this vendor image, without recording audio."""
import argparse
from pathlib import Path
import signal
import subprocess
import threading

SOURCE = "Tutor_USB_Mic"


def pactl(*args):
    result = subprocess.run(["pactl", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, timeout=4)
    if result.returncode:
        raise OSError("PulseAudio is not ready")
    return result.stdout.strip()


def ensure_microphone():
    """Use stable ALSA card ID, not enumeration index; retry when USB/Pulse returns."""
    present = Path("/proc/asound/SF560").exists()
    sources = [line.split() for line in pactl("list", "short", "sources").splitlines()]
    existing = any(len(row) > 1 and row[1] == SOURCE for row in sources)
    if not present:
        if existing:
            # Release stale ownership after unplug, so the next plug can reopen ALSA.
            for row in pactl("list", "short", "modules").splitlines():
                fields = row.split()
                if len(fields) > 2 and fields[1] == "module-alsa-source" and f"source_name={SOURCE}" in fields:
                    pactl("unload-module", fields[0])
        return False
    if not existing:
        pactl("load-module", "module-alsa-source", "device=hw:CARD=SF560,DEV=0",
              f"source_name={SOURCE}", "format=s16le", "rate=48000", "channels=2",
              "tsched=0", "control=Mic", "ignore_dB=1")
        # This mic advertises an unusual 3996-step gain range. Ignore its dB map.
        pactl("set-source-volume", SOURCE, "65%")
        pactl("set-source-mute", SOURCE, "0")
    if pactl("get-default-source") != SOURCE:
        pactl("set-default-source", SOURCE)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    while not stop.is_set():
        try:
            if ensure_microphone():
                from .echo import ensure_echo
                try:
                    ensure_echo()
                except (OSError, subprocess.SubprocessError):
                    pass  # Conversation falls back to turn-taking if AEC is unavailable.
        except (OSError, subprocess.SubprocessError):
            if args.once:
                raise SystemExit("Microphone setup unavailable")
        if args.once:
            return
        stop.wait(5)


if __name__ == "__main__":
    main()
