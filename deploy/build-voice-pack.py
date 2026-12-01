"""Generate public demo and wake acknowledgement phrases with local Piper inference."""
import argparse
import hashlib
import json
from pathlib import Path
import wave

from piper import PiperVoice, SynthesisConfig
from tutor.demos import DEMOS
from tutor.narration import WAKE_REPLY, SESSION_CUES, voice_clip_path
from tutor.safety import install_offline_network_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    install_offline_network_guard()
    args.output.mkdir(parents=True, exist_ok=True)
    voice = PiperVoice.load(str(args.model))
    config = SynthesisConfig(length_scale=1.12, volume=.65)
    clips = []
    cues = [{"name": name, "audio_cue": text} for name, text in SESSION_CUES.items()]
    for demo in [*DEMOS, {"name":"Wake acknowledgement", "audio_cue":WAKE_REPLY}, *cues]:
        text = demo["audio_cue"]
        target = voice_clip_path(text, args.output)
        with wave.open(str(target), "wb") as recording:
            voice.synthesize_wav(text, recording, syn_config=config)
        with wave.open(str(target), "rb") as recording:
            seconds = recording.getnframes()/recording.getframerate()
            if recording.getnchannels() != 1 or recording.getsampwidth() != 2 or not .2 < seconds < 12:
                raise ValueError("Invalid or excessively long generated speech")
        clips.append({"text":text, "file":target.name, "seconds":round(seconds,3)})
        print(f'Generated {demo["name"]}: {seconds:.2f}s', flush=True)
    (args.output/"manifest.json").write_text(json.dumps({
        "engine":"piper-tts 1.8.0", "voice":args.model.stem,
        "model_sha256":hashlib.sha256(args.model.read_bytes()).hexdigest(),
        "length_scale":1.12, "volume":.65, "clips":clips,
    }, indent=2)+"\n")


if __name__ == "__main__":
    main()
