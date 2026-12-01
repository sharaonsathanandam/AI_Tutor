import io
import subprocess
import threading
import tempfile
from pathlib import Path
import unittest
import wave
from unittest.mock import Mock, patch

from tutor import mic_setup
from tutor.narration import Narrator, synthesize, voice_clip_path


class MicrophoneSetupTests(unittest.TestCase):
    def test_missing_device_does_not_create_or_select_capture_source(self):
        with patch.object(mic_setup.Path, "exists", return_value=False), patch.object(mic_setup, "pactl", return_value="") as command:
            self.assertFalse(mic_setup.ensure_microphone())
        self.assertEqual(command.call_count, 1)

    def test_existing_input_is_not_reloaded_or_volume_reset(self):
        outputs = ["3 Tutor_USB_Mic module-alsa-source.c s16le 2ch 48000Hz IDLE", "Tutor_USB_Mic"]
        with patch.object(mic_setup.Path, "exists", return_value=True), patch.object(mic_setup, "pactl", side_effect=outputs) as command:
            self.assertTrue(mic_setup.ensure_microphone())
        self.assertEqual(command.call_count, 2)

    def test_reconnection_loads_stable_card_and_replaces_monitor_default(self):
        with patch.object(mic_setup.Path, "exists", return_value=True), patch.object(mic_setup, "pactl", return_value="") as command:
            self.assertTrue(mic_setup.ensure_microphone())
        calls = [call.args for call in command.call_args_list]
        self.assertIn("device=hw:CARD=SF560,DEV=0", calls[1])
        self.assertIn(("set-default-source", "Tutor_USB_Mic"), calls)
        self.assertIn(("set-source-mute", "Tutor_USB_Mic", "0"), calls)

    def test_unplug_releases_only_owned_source_module(self):
        outputs = ["3 Tutor_USB_Mic module-alsa-source.c s16le", "22 module-alsa-sink device=hw:1,0\n37 module-alsa-source device=hw:2,0 source_name=Tutor_USB_Mic", ""]
        with patch.object(mic_setup.Path, "exists", return_value=False), patch.object(mic_setup, "pactl", side_effect=outputs) as command:
            self.assertFalse(mic_setup.ensure_microphone())
        command.assert_called_with("unload-module", "37")


class NarrationTests(unittest.TestCase):
    def test_neural_clip_plays_without_invoking_synthesizer(self):
        with tempfile.TemporaryDirectory() as folder, patch('tutor.narration.VOICE_DIR',Path(folder)):
            path = voice_clip_path('See the red ball.')
            with wave.open(str(path),'wb') as writer:
                writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(22050)
                writer.writeframes(b'\0\1'*2205)
            with patch('tutor.narration.subprocess.run',side_effect=AssertionError('Unexpected synthesis')):
                rate, pcm = synthesize('See the red ball.')
            self.assertEqual((rate,pcm),(22050,b'\0\1'*2205))
            self.assertNotEqual(path,voice_clip_path('Changed wording.'))

    def test_corrupt_clip_uses_local_fallback(self):
        output = io.BytesIO()
        with wave.open(output,'wb') as writer:
            writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(22050)
            writer.writeframes(b'\0\1'*100)
        with tempfile.TemporaryDirectory() as folder, patch('tutor.narration.VOICE_DIR',Path(folder)):
            voice_clip_path('See the ball.').write_bytes(b'bad wav')
            with patch('tutor.narration.subprocess.run',return_value=subprocess.CompletedProcess([],0,output.getvalue())) as run:
                self.assertEqual(synthesize('See the ball.')[0],22050)
            self.assertEqual(run.call_args.args[0][0],'espeak-ng')

    def test_local_synthesis_extracts_pcm_and_passes_text_as_stdin(self):
        output = io.BytesIO()
        with wave.open(output, "wb") as writer:
            writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(22050)
            writer.writeframes(b"\0\1"*2205)
        with patch("tutor.narration.subprocess.run", return_value=subprocess.CompletedProcess([],0,output.getvalue())) as run:
            rate, pcm = synthesize("See the red ball.")
        self.assertEqual(rate,22050)
        self.assertEqual(pcm,b"\0\1"*2205)
        self.assertEqual(run.call_args.args[0][0],"espeak-ng")
        self.assertEqual(run.call_args.kwargs["input"],b"See the red ball.")
        self.assertNotIn("shell",run.call_args.kwargs)

    def test_cancelled_speech_never_starts_speaker(self):
        narrator = Narrator()
        cancel = threading.Event(); cancel.set()
        with patch("tutor.narration.synthesize",return_value=(22050,b"\0\0"*20)), patch("tutor.narration.subprocess.Popen") as player:
            narrator._play("See the ball.",cancel)
        player.assert_not_called()
        self.assertEqual(narrator.level,0)

    def test_missing_local_speech_software_degrades_without_network(self):
        with patch("tutor.narration.shutil.which",return_value=None), patch("tutor.narration.subprocess.Popen") as player:
            narrator = Narrator()
            narrator.speak("See the ball.")
            narrator.close()
        player.assert_not_called()
        self.assertTrue(narrator.failed)


if __name__ == "__main__":
    unittest.main()
