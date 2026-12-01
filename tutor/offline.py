"""Supervise local conversation in a separate process; no cloud credentials."""
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time

from .protocol import parse_scene

ROOT = Path(__file__).resolve().parent.parent


def run_offline(emit, stop, source=None, sink=None, idle_seconds=30, max_seconds=120):
    command = [str(ROOT / "voice-venv/bin/python"), "-m", "tutor.offline_worker",
               "--source", source or "Tutor_USB_Mic", "--idle-seconds", str(idle_seconds)]
    if sink:
        command += ["--sink", sink]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               cwd=ROOT, start_new_session=True)
    deadline = time.monotonic() + max_seconds
    pending = b""
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while not stop.is_set() and time.monotonic() < deadline:
                if not selector.select(.1):
                    continue
                data = process.stdout.read1(4096)
                if not data:
                    break
                pending += data
                if len(pending) > 65536:
                    raise ValueError("Oversized offline event")
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    event = json.loads(line)
                    kind, value, turn = event["kind"], event.get("value"), event.get("turn", 0)
                    if kind == "scene":
                        value = parse_scene(value)
                    elif kind not in ("status", "audio_start", "audio_idle", "level", "turn_end", "wifi_setup", "interrupt"):
                        continue
                    emit(kind, value, turn)
    finally:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL); process.wait()
        process.stdout.close()
        emit("stopped", "Offline conversation finished")
