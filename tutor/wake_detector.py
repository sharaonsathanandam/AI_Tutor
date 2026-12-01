"""Offline wake phrase matching. Audio/transcripts are never stored or emitted."""
import argparse
import json
import signal
import subprocess
import time
import wave

from .safety import install_offline_network_guard

DEFAULT_MIN_CONFIDENCE = .65


def phrase_matches(result, phrase, min_confidence=DEFAULT_MIN_CONFIDENCE):
    words = result.get("text", "").lower().split()
    expected = phrase.lower().split()
    if words != expected:
        return False
    confidences = [item.get("conf", 0) for item in result.get("result", [])]
    return len(confidences) == len(expected) > 0 and min(confidences) >= min_confidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--phrase", default="libby")
    parser.add_argument("--source", default="Tutor_USB_Mic")
    parser.add_argument("--min-confidence", type=float, default=DEFAULT_MIN_CONFIDENCE,
                        help="Minimum confidence for each word of the exact wake phrase.")
    parser.add_argument("--test-wav", help="Use a synthetic test clip instead of the microphone")
    args = parser.parse_args()
    if not 0 <= args.min_confidence <= 1:
        parser.error("--min-confidence must be between 0 and 1")
    install_offline_network_guard()
    from vosk import Model, KaldiRecognizer, SetLogLevel
    SetLogLevel(-1)
    model = Model(args.model)  # Explicit local path; never auto-download a model.
    rate = 16000
    def recognizer():
        engine = KaldiRecognizer(model,rate,json.dumps([args.phrase.lower(),"[unk]"]))
        engine.SetWords(True)
        return engine
    def emit(event):
        print(json.dumps({"event":event}),flush=True)
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    if args.test_wav:
        with wave.open(args.test_wav,"rb") as audio:
            if audio.getnchannels()!=1 or audio.getsampwidth()!=2:
                raise ValueError("Test audio must be mono PCM16")
            rate=audio.getframerate()
            engine=recognizer()
            while data:=audio.readframes(4000):
                if engine.AcceptWaveform(data) and phrase_matches(json.loads(engine.Result()),args.phrase,args.min_confidence):
                    emit("wake")
            if phrase_matches(json.loads(engine.FinalResult()),args.phrase,args.min_confidence):
                emit("wake")
        return
    while True:
        recorder=None
        try:
            engine=recognizer()
            recorder=subprocess.Popen(["parec","--raw","--format=s16le","--rate=16000",
                "--channels=1","--latency-msec=80","--device="+args.source],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            # First PCM proves the source is available, rather than just a process.
            data=recorder.stdout.read(4000)
            if not data:
                raise OSError("Microphone unavailable")
            emit("wake_ready")
            last_wake=0
            while data:
                if engine.AcceptWaveform(data):
                    result=json.loads(engine.Result())
                    if phrase_matches(result,args.phrase,args.min_confidence) and time.monotonic()-last_wake>5:
                        emit("wake")
                        last_wake=time.monotonic()
                data=recorder.stdout.read(4000)
        except OSError:
            pass
        finally:
            if recorder:
                if recorder.poll() is None:
                    recorder.terminate()
                    try:
                        recorder.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        recorder.kill(); recorder.wait()
                recorder.stdout.close()
        emit("wake_unavailable")
        time.sleep(5)


if __name__ == "__main__":
    main()
