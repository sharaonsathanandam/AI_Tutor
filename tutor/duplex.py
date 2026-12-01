"""Local speech turn events and interruptible inference. No audio/transcript logs."""
import json
import os
import queue
import selectors
import subprocess
import sys
import threading
import time
from .languages import has_tamil, cue


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()


class SpeechGate:
    """Announce speech after two nonempty partials; retain the complete utterance."""
    def __init__(self, send):
        self.send = send
        self.reset()

    def reset(self):
        self.ticks, self.announced = 0, False

    def update(self, text, final=False):
        text = text.strip()
        if text:
            self.ticks += 1
            if not self.announced and (final or self.ticks >= 2):
                self.send("speech", None)
                self.announced = True
            if final:
                self.send("utterance", text[:400])
        if final:
            self.reset()


class Listener:
    def __init__(self, model, source, playback_active, echo_available):
        self.model, self.source = model, source
        self.playback_active, self.echo_available = playback_active, echo_available
        self.events = queue.Queue(maxsize=16)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def send(self, kind, value):
        try:
            self.events.put_nowait((kind, value))
        except queue.Full:
            self.stop.set()  # Fail closed; never grow a backlog of speech.

    def start(self):
        self.thread.start()

    def _run(self):
        from vosk import KaldiRecognizer
        recognizer = KaldiRecognizer(self.model, 16000)
        gate = SpeechGate(self.send)
        recorder = None
        muted_until, speaking_since = 0, None
        try:
            recorder = subprocess.Popen(["parec", "--raw", "--format=s16le", "--rate=16000",
                "--channels=1", "--latency-msec=40", "--device="+self.source],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            with selectors.DefaultSelector() as selector:
                selector.register(recorder.stdout, selectors.EVENT_READ)
                while not self.stop.is_set():
                    if not selector.select(.1):
                        continue
                    data = os.read(recorder.stdout.fileno(), 2560)
                    if not data:
                        raise OSError("Capture stopped")
                    now = time.monotonic()
                    if not self.echo_available:
                        if self.playback_active.is_set():
                            muted_until = now+.4
                        if now < muted_until:
                            recognizer.Reset(); gate.reset(); speaking_since = None
                            continue
                    final = recognizer.AcceptWaveform(data)
                    result = json.loads(recognizer.Result() if final else recognizer.PartialResult())
                    text = result.get("text" if final else "partial", "")
                    gate.update(text, final)
                    if final:
                        speaking_since = None
                    elif text:
                        speaking_since = speaking_since or now
                        if now-speaking_since > 15:
                            gate.update(json.loads(recognizer.FinalResult()).get("text", ""), True)
                            recognizer.Reset(); speaking_since = None
        except (OSError, ValueError):
            self.send("unavailable", None)
        finally:
            if recorder:
                terminate(recorder)
                recorder.stdout.close()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)


class Generation:
    def __init__(self, text, history, voice_only=False, language='auto'):
        self.process = subprocess.Popen([sys.executable, "-m", "tutor.qwen_turn"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.process.stdin.write(json.dumps({"text": text, "history": history[-4:],
            "voice_only": voice_only, "language": language}, ensure_ascii=False).encode())
        self.process.stdin.close()
        self.started = time.monotonic()

    def done(self):
        return self.process.poll() is not None

    def result(self):
        data = self.process.stdout.read(32769)
        self.process.stdout.close()
        if self.process.returncode or len(data) > 32768:
            raise ValueError("Local generation failed")
        return json.loads(data)

    def cancel(self):
        terminate(self.process)
        self.process.stdout.close()


class SpeechJob:
    def __init__(self, speaker, text, turn, playback_active):
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.failed = False
        def run():
            try:
                speaker.say(text, turn, self.cancelled, playback_active)
            except (OSError, ValueError, subprocess.SubprocessError):
                self.failed = True
            finally:
                self.done.set()
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def cancel(self):
        self.cancelled.set()


def command_for(text):
    text = text.lower().strip().rstrip(".!?")
    if text in {'speak tamil', 'talk in tamil', 'தமிழில் பேசு', 'தமிழில் பேசுங்கள்', 'தமிழ்ல பேசு'}:
        return 'tamil'
    if text in {'speak english', 'talk in english', 'ஆங்கிலத்தில் பேசு', 'இங்கிலீஷ்ல பேசு'}:
        return 'english'
    if text in {'automatic language', 'match my language', 'என் மொழியில் பேசு'}:
        return 'auto'
    tamil = {'தூங்கு': 'sleep', 'பிறகு பேசலாம்': 'sleep', 'போதும்': 'sleep',
             'நிறுத்து': 'stop', 'கொஞ்சம் இரு': 'stop', 'பேசலாம்': 'voice',
             'படம் வேண்டாம்': 'voice', 'படம் காட்டு': 'pictures', 'படங்கள் காட்டு': 'pictures'}
    if text in tamil:
        return tamil[text]
    if text in {"go to sleep", "goodbye", "bye lib", "thank you goodbye"}:
        return "sleep"
    if text in {"stop", "wait", "hold on"}:
        return "stop"
    if text in {"just talk", "no pictures", "voice only", "let's just talk", "lets just talk"}:
        return "voice"
    if text in {"show pictures", "show me pictures", "use pictures", "turn on pictures"}:
        return "pictures"
    if text in {"set up wifi", "set up wi fi", "setup wifi", "set up wi-fi", "connect wifi", "connect wi fi"}:
        return "wifi"
    return None


class Conversation:
    """One active reply; only fully played answers are committed to context."""
    def __init__(self, speaker, emit, playback_active, clock=time.monotonic,
                 generation_factory=Generation, speech_factory=SpeechJob):
        self.speaker, self.emit, self.playback_active = speaker, emit, playback_active
        self.clock, self.generation_factory, self.speech_factory = clock, generation_factory, speech_factory
        self.history = []
        self.generation = self.speech = self.pending_history = None
        self.voice_only = self.finishing = self.finished = False
        self.thinking_cue = False
        self.turn = 0
        self.last_activity = clock()
        self.language = 'auto'
        self.cue_language = 'en'

    @property
    def busy(self):
        return self.generation is not None or self.speech is not None

    def interrupt(self):
        if self.generation:
            self.generation.cancel(); self.generation = None
        if self.speech:
            self.speech.cancel(); self.speech = None
        self.pending_history = None
        self.turn += 1
        self.emit("interrupt", None, self.turn)

    def say(self, text, scene=None, history=None):
        if self.speech:
            self.speech.cancel()
        self.turn += 1
        self.emit("scene", scene or {"audio_cue": text, "render": [{"primitive": "audio_ring", "color": "green"}]}, self.turn)
        self.pending_history = history
        self.speech = self.speech_factory(self.speaker, text, self.turn, self.playback_active)

    def handle(self, kind, text=None):
        if self.finishing:
            return
        self.last_activity = self.clock()
        if kind == "unavailable":
            self.interrupt(); self.finished = True
            return
        if kind == "speech":
            if self.busy:
                self.interrupt()
            self.emit("status", "Listening · offline")
            return
        if kind != "utterance" or not text:
            return
        self.cue_language = 'ta' if self.language == 'ta' or (self.language == 'auto' and has_tamil(text)) else 'en'
        self.interrupt()
        command = command_for(text)
        if command == "sleep":
            self.finishing = True
            self.say(cue('bye', self.cue_language))
        elif command == "wifi":
            self.finishing = True
            self.say("If you need Wi-Fi, scan the code.")
            self.emit("wifi_setup")
        elif command == "stop":
            self.emit("status", "Listening · offline")
        elif command in ('tamil', 'english', 'auto'):
            self.language = {'tamil': 'ta', 'english': 'en', 'auto': 'auto'}[command]
            self.cue_language = 'ta' if command == 'tamil' else 'en'
            self.say({'tamil': 'சரி, தமிழில் பேசலாம்.', 'english': "Sure. Let's speak English.",
                      'auto': "I'll follow your language."}[command])
        elif command in ("voice", "pictures"):
            self.voice_only = command == "voice"
            self.say(cue('voice' if self.voice_only else 'pictures', self.cue_language))
        else:
            self.thinking_cue = False
            self.emit("status", "Thinking · offline")
            self.generation = self.generation_factory(text, self.history, self.voice_only, self.language)

    def tick(self):
        if self.speech and self.speech.done.is_set():
            if self.pending_history is not None and not self.speech.failed and not self.speech.cancelled.is_set():
                self.history = self.pending_history[-6:]
            self.speech = self.pending_history = None
            self.last_activity = self.clock()
            if self.finishing:
                self.finished = True
            elif self.generation is None:
                self.emit("status", "Listening · offline")
        if self.generation:
            if self.generation.done():
                generation, self.generation = self.generation, None
                try:
                    result = generation.result()
                    self.say(result["scene"]["audio_cue"], result["scene"], result["history"])
                except (OSError, ValueError, KeyError, TypeError):
                    self.say(cue('retry', self.cue_language))
            elif self.clock()-self.generation.started > (90 if os.environ.get('TUTOR_MULTILINGUAL') == '1' else 50):
                self.generation.cancel(); self.generation = None
                self.say(cue('slow', self.cue_language))
            elif not self.thinking_cue and self.clock()-self.generation.started > 2:
                self.thinking_cue = True
                self.say(cue('think', self.cue_language))

    def close(self):
        self.interrupt()
