"""Manage a separate, local-only keyword detector without loading ASR into the UI."""
from pathlib import Path
import json
import subprocess
import threading

ROOT = Path(__file__).resolve().parent.parent


class WakeListener:
    def __init__(self, emit, phrase="libby", source="Tutor_USB_Mic"):
        self.emit, self.phrase, self.source = emit, phrase, source
        self.process = self.reader = None

    def start(self):
        if self.process and self.process.poll() is None:
            return
        python = ROOT/"wake-venv/bin/python"
        model = ROOT/"wake-model/vosk-model-small-en-us-0.15"
        if not python.exists() or not model.is_dir():
            self.emit("wake_unavailable", None)
            return
        self.process = subprocess.Popen([str(python), "-m", "tutor.wake_detector",
            "--model", str(model), "--phrase", self.phrase, "--source", self.source],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=str(ROOT))
        process = self.process
        def read_events():
            try:
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                        if event.get("event") in ("wake", "wake_ready", "wake_unavailable"):
                            self.emit(event["event"], None)
                    except (ValueError, TypeError):
                        pass
            finally:
                process.stdout.close()
                if self.process is process:
                    self.emit("wake_unavailable", None)
        self.reader = threading.Thread(target=read_events, daemon=True)
        self.reader.start()

    def close(self):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if self.reader:
            self.reader.join(timeout=2)
            self.reader = None
