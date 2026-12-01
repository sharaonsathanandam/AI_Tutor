"""Local neural speech clips, with eSpeak fallback; no microphone or cloud service."""
import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import threading
import time
import wave

from .audio import pcm_level

VOICE_DIR = Path(__file__).resolve().parent.parent / "voices"
WAKE_REPLY = "I'm here."
SESSION_CUES = {
    "sleep": "Going to sleep. See you soon!",
    "idle": "I'll be here when you're ready.",
    "limit": "Let's take a little break. We can talk again soon.",
    "error": "I can't connect right now. Please ask a grown-up to help.",
    "response_timeout": "My reply didn't come through. Say Libby and ask again.",
}


def voice_clip_path(text, directory=None):
    return (VOICE_DIR if directory is None else Path(directory)) / (hashlib.sha256(text.encode("utf-8")).hexdigest() + ".wav")


def read_pcm(source, max_seconds=12):
    with wave.open(source, "rb") as recording:
        if recording.getnchannels() != 1 or recording.getsampwidth() != 2:
            raise ValueError("Local narration requires mono PCM16")
        rate = recording.getframerate()
        if not 8000 <= rate <= 48000:
            raise ValueError("Unsupported narration rate")
        pcm = recording.readframes(rate * max_seconds)
        if not pcm:
            raise ValueError("Empty narration")
        return rate, pcm


def synthesize(text):
    try:
        return read_pcm(str(voice_clip_path(text)))
    except (OSError, ValueError, EOFError, wave.Error):
        pass  # Missing/stale/corrupt clips never stop the display.
    result = subprocess.run(
        ["espeak-ng", "--stdout", "--stdin", "-v", "en-us", "-s", "135", "-a", "65"],
        input=text.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=5, check=True,
    )
    return read_pcm(io.BytesIO(result.stdout))


class Narrator:
    def __init__(self, sink=None):
        self.sink = sink
        self.available = bool(shutil.which("pacat") and (VOICE_DIR.is_dir() or shutil.which("espeak-ng")))
        self.level, self.anchor = 0, None
        self.failed = False
        self._cancel = threading.Event()
        self._worker = None
        self._player = None
        self._cache = {}

    def speak(self, text):
        self.close()
        self.anchor, self.failed = None, False
        if not self.available:
            self.failed = True
            return
        self._cancel = threading.Event()
        self._worker = threading.Thread(target=self._play, args=(text, self._cancel), daemon=True)
        self._worker.start()

    def _play(self, text, cancel):
        player = None
        try:
            if text not in self._cache:
                rate, pcm = synthesize(text)
                if len(self._cache) >= 16:
                    self._cache.clear()
                self._cache[text] = rate, pcm
            rate, pcm = self._cache[text]
            if cancel.is_set():
                return
            command = ["pacat", "--playback", "--raw", "--format=s16le",
                       "--channels=1", f"--rate={rate}", "--latency-msec=40"]
            if self.sink:
                command.append("--device=" + self.sink)
            player = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self._player = player
            chunk_size = int(rate*.04)*2
            self.anchor = time.monotonic() + .04
            for offset in range(0, len(pcm), chunk_size):
                if cancel.is_set():
                    return
                chunk = pcm[offset:offset+chunk_size]
                player.stdin.write(chunk)
                player.stdin.flush()
                self.level = pcm_level(chunk)
                if cancel.wait(len(chunk)/(rate*2)):
                    return
            player.stdin.close()
            player.wait(timeout=2)
            if player.returncode:
                raise OSError("Local speaker playback failed")
        except (OSError, ValueError, subprocess.SubprocessError, wave.Error):
            if not cancel.is_set():
                self.failed = True
        finally:
            if player:
                if player.poll() is None:
                    player.kill()
                player.wait()
                if player.stdin and not player.stdin.closed:
                    try:
                        player.stdin.close()
                    except BrokenPipeError:
                        pass
            self.level = 0

    def speak_and_wait(self, text):
        """Finish a local readiness cue before cloud microphone capture starts."""
        self.speak(text)
        if self._worker:
            self._worker.join(timeout=6)
            if self._worker.is_alive():
                self.close()
                raise OSError("Readiness playback timed out")
        if self.failed:
            raise OSError("Readiness playback failed")

    def close(self):
        self._cancel.set()
        player = self._player
        if player and player.poll() is None:
            try:
                player.terminate()
            except ProcessLookupError:
                pass
        if self._worker:
            self._worker.join(timeout=6)
        self._player = self._worker = None
        self.level = 0
