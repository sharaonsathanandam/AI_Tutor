"""Offline English/Tamil recognition, with continuous capture during decoding."""
import os
from pathlib import Path
import selectors
import subprocess
import threading
import time

from .duplex import Listener, terminate
from .languages import has_tamil

ROOT = Path(__file__).resolve().parent.parent


def load_recognizer():
    return BilingualRecognizer()


def tamil_sample_count(count):
    # sherpa-onnx 2.0.1 caps Whisper output at six tokens/audio-second.
    # Tamil needs more tokens: silence extends the budget, not the recording.
    return min(28*16000, max(10*16000, count*3))


def whisper_model(tamil=False):
    import sherpa_onnx
    root = ROOT / ('speech-models/whisper-tamil' if tamil else 'speech-models/whisper-small')
    prefix = '' if tamil else 'small-'
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=str(root / (prefix+'encoder.int8.onnx')),
        decoder=str(root / (prefix+'decoder.int8.onnx')),
        tokens=str(root / (prefix+'tokens.txt')), language='ta' if tamil else '', task='transcribe',
        num_threads=4, tail_paddings=400, debug=False)


class BilingualRecognizer:
    def __init__(self):
        self.general = whisper_model()
        self.tamil = None

    @staticmethod
    def decode(model, samples):
        stream = model.create_stream()
        stream.accept_waveform(16000, samples)
        model.decode_stream(stream)
        return stream.result.text.strip(), getattr(stream.result, 'lang', '')

    def transcribe(self, samples):
        import numpy as np
        text, language = self.decode(self.general, samples)
        if has_tamil(text) or language in ('ta', 'ml', 'te', 'kn', '<|ta|>'):
            if self.tamil is None:
                self.tamil = whisper_model(tamil=True)
            samples = np.pad(samples, (0, max(0, tamil_sample_count(len(samples))-len(samples))))
            text, _ = self.decode(self.tamil, samples)
        elif language not in ('', 'en', '<|en|>'):
            text = ''
        return text


class LatestUtterance:
    """One pending utterance; a newer voice start invalidates old recognition."""
    def __init__(self, send):
        self.send = send
        self.lock = threading.Lock()
        self.version = 0
        self.pending = None
        self.started = None

    def begin(self):
        with self.lock:
            self.version += 1
            self.pending = None
            self.started = time.monotonic()
            self.send('speech', None)

    def submit(self, samples):
        with self.lock:
            self.pending = (self.version, samples)

    def take(self):
        with self.lock:
            pending, self.pending = self.pending, None
            return pending

    def publish(self, version, text):
        with self.lock:
            if version != self.version:
                return False
            self.started = None
            if text:
                self.send('utterance', text[:400])
            else:
                self.send('status', 'Listening · English / Tamil')
            return True


class SpeechBuffer:
    """Keep a short pre-roll so VAD confirmation cannot clip the first word."""
    def __init__(self, pre_bytes=32000, max_bytes=16*32000):
        self.pre_bytes, self.max_bytes = pre_bytes, max_bytes
        self.history = bytearray()
        self.active = None

    def feed(self, block):
        self.history.extend(block)
        del self.history[:-self.pre_bytes]
        if self.active is not None:
            self.active.extend(block[:max(0, self.max_bytes-len(self.active))])

    def begin(self):
        self.active = bytearray(self.history)

    def finish(self):
        audio, self.active = self.active, None
        return bytes(audio) if audio is not None else b''

    def reset(self):
        self.history.clear()
        self.active = None


class BilingualListener(Listener):
    def __init__(self, model, source, playback_active, echo_available):
        super().__init__(model, source, playback_active, echo_available)
        self.turns = LatestUtterance(self.send)
        self.decoder = threading.Thread(target=self._decode, daemon=True)

    def start(self):
        self.decoder.start()
        super().start()

    def _decode(self):
        try:
            while not self.stop.wait(.03):
                item = self.turns.take()
                if item is None:
                    continue
                version, samples = item
                text = self.model.transcribe(samples)
                if not self.stop.is_set():
                    self.turns.publish(version, text)
        except Exception:
            self.send('unavailable', None)

    def _run(self):
        try:
            self._capture()
        except Exception:
            self.send('unavailable', None)

    def _capture(self):
        import numpy as np
        import sherpa_onnx
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(ROOT / 'speech-models/vad/silero_vad.onnx')
        config.silero_vad.min_speech_duration = .3
        config.silero_vad.min_silence_duration = .7
        config.silero_vad.max_speech_duration = 14
        config.silero_vad.threshold = .6
        config.sample_rate = 16000
        config.num_threads = 1
        vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=20)
        recorder = None
        pending = b''
        speech_buffer = SpeechBuffer()
        detected, muted_until, activity_at = False, 0, 0
        try:
            recorder = subprocess.Popen(['parec', '--raw', '--format=s16le', '--rate=16000',
                '--channels=1', '--latency-msec=40', '--device='+self.source],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            with selectors.DefaultSelector() as selector:
                selector.register(recorder.stdout, selectors.EVENT_READ)
                while not self.stop.is_set():
                    if not selector.select(.1):
                        continue
                    data = os.read(recorder.stdout.fileno(), 2560)
                    if not data:
                        raise OSError('Capture stopped')
                    now = time.monotonic()
                    if not self.echo_available:
                        if self.playback_active.is_set():
                            muted_until = now+.4
                        if now < muted_until:
                            vad.reset(); pending = b''; detected = False; speech_buffer.reset()
                            continue
                    pending += data
                    frame_bytes = config.silero_vad.window_size*2
                    while len(pending) >= frame_bytes:
                        block, pending = pending[:frame_bytes], pending[frame_bytes:]
                        speech_buffer.feed(block)
                        vad.accept_waveform(np.frombuffer(block, dtype='<i2').astype(np.float32)/32768)
                        speech = vad.is_speech_detected()
                        if speech and not detected:
                            speech_buffer.begin()
                            self.turns.begin()
                        detected = speech
                        while not vad.empty():
                            audio = speech_buffer.finish()
                            samples = (np.frombuffer(audio, dtype='<i2').astype(np.float32)/32768
                                       if audio else np.array(vad.front.samples, dtype=np.float32, copy=True))
                            vad.pop()
                            self.turns.submit(samples[:16000*16])
                            self.send('status', 'Understanding · English / Tamil')
                            detected = False
                    if self.turns.started is not None:
                        if now-self.turns.started > 60:
                            raise OSError('Recognition timed out')
                        if now-activity_at > 1:
                            self.send('activity', None)
                            activity_at = now
        except Exception:
            self.send('unavailable', None)
        finally:
            if recorder:
                terminate(recorder)
                recorder.stdout.close()

    def close(self):
        super().close()
        self.decoder.join(timeout=.2)
