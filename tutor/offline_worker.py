"""Local Vosk -> Qwen -> Piper voice loop. Speech/history remain in memory only."""
import argparse
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import queue
import time

from .audio import pcm_level
from .narration import read_pcm, voice_clip_path, WAKE_REPLY
from .safety import install_offline_network_guard
from .languages import speech_segments

ROOT = Path(__file__).resolve().parent.parent
EVENT_LOCK = threading.Lock()


def emit(kind, value=None, turn=0):
    with EVENT_LOCK:
        print(json.dumps({"kind": kind, "value": value, "turn": turn}), flush=True)


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()


class Speaker:
    def __init__(self, sink=None):
        from piper import PiperVoice, SynthesisConfig
        self.voice = PiperVoice.load(str(ROOT / "voice-models/hfc_female/en_US-hfc_female-medium.onnx"))
        self.config = SynthesisConfig(length_scale=1.12, volume=.65)
        self.sink = sink
        self.lock = threading.Lock()
        self.tamil_voice = None

    def synthesize(self, text, cancel):
        import wave
        from piper import PiperVoice
        rate, pieces = None, []
        for language, phrase in speech_segments(text):
            if cancel.is_set():
                return 22050, b''
            voice = self.voice
            if language == 'ta':
                if self.tamil_voice is None:
                    self.tamil_voice = PiperVoice.load(str(ROOT / 'voice-models/tamil/ta_IN-rasa_female-medium.onnx'))
                voice = self.tamil_voice
            buffer = io.BytesIO()
            with wave.open(buffer, 'wb') as recording:
                voice.synthesize_wav(phrase, recording, syn_config=self.config)
            buffer.seek(0)
            segment_rate, pcm = read_pcm(buffer, max_seconds=30)
            if rate is not None and segment_rate != rate:
                raise ValueError('Voice sample rates differ')
            rate = segment_rate
            pieces.append(pcm)
        return rate or 22050, b''.join(pieces)

    def say(self, text, turn=0, cancel=None, playback_active=None):
        cancel = cancel or threading.Event()
        playback_active = playback_active or threading.Event()
        with self.lock:
            if not cancel.is_set():
                self._say(text, turn, cancel, playback_active)

    def _say(self, text, turn, cancel, playback_active):
        path = voice_clip_path(text)
        if path.exists():
            rate, pcm = read_pcm(str(path))
        else:
            rate, pcm = self.synthesize(text, cancel)
        if cancel.is_set():
            return
        command = ["pacat", "--playback", "--raw", "--format=s16le", "--channels=1",
                   f"--rate={rate}", "--latency-msec=40"]
        if self.sink:
            command.append("--device="+self.sink)
        player = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        playback_active.set()
        try:
            emit("audio_start", {"time": time.monotonic()+.04}, turn)
            chunk_size = int(rate*.04)*2
            for offset in range(0, len(pcm), chunk_size):
                if cancel.is_set():
                    return
                chunk = pcm[offset:offset+chunk_size]
                player.stdin.write(chunk); player.stdin.flush()
                emit("level", pcm_level(chunk), turn)
                if cancel.wait(len(chunk)/(rate*2)):
                    return
            player.stdin.close()
            player.wait(timeout=3)
            if player.returncode:
                raise OSError("Speaker stopped")
            if not cancel.is_set():
                emit("audio_idle", None, turn)
        finally:
            terminate(player)
            playback_active.clear()
            if not player.stdin.closed:
                player.stdin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="Tutor_USB_Mic")
    parser.add_argument("--sink")
    parser.add_argument("--idle-seconds", type=int, default=30)
    args = parser.parse_args()
    install_offline_network_guard()
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    emit("status", "Getting ready · offline")
    from .echo import conversation_devices
    from .duplex import Listener, Conversation
    if os.environ.get('TUTOR_MULTILINGUAL') == '1':
        from .bilingual import BilingualListener, load_recognizer
        model = load_recognizer()
        Listener = BilingualListener
    else:
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)
        model = Model(str(ROOT / "wake-model/vosk-model-small-en-us-0.15"))
    source, sink, echo_available = conversation_devices(args.source, args.sink)
    speaker = Speaker(sink)
    speaker.say(WAKE_REPLY)
    playback_active = threading.Event()
    listener = Listener(model, source, playback_active, echo_available)
    conversation = Conversation(speaker, emit, playback_active)
    emit("status", "Listening · offline" if echo_available else "Listening · take turns")
    listener.start()
    try:
        while not conversation.finished:
            conversation.tick()
            try:
                kind, text = listener.events.get(timeout=.04)
                if kind == 'status':
                    emit(kind, text)
                else:
                    conversation.handle(kind, text)
            except queue.Empty:
                pass
            if listener.stop.is_set():
                break
            if not conversation.busy and time.monotonic()-conversation.last_activity > args.idle_seconds:
                break
    finally:
        listener.close()
        conversation.close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError):
        emit("status", "Offline voice unavailable")
