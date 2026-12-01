import io
import json
import unittest
import wave
from unittest.mock import Mock, patch

from tutor.bilingual import LatestUtterance, tamil_sample_count, BilingualRecognizer, SpeechBuffer
from tutor.duplex import command_for
from tutor.languages import cue, has_tamil, speech_segments
from tutor.qwen import QwenConversation, visual_scene
from tutor.narration import read_pcm


class BilingualTests(unittest.TestCase):
    def test_dynamic_speech_can_exceed_short_demo_clip_limit(self):
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as output:
            output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000)
            output.writeframes(b'\0'*(8000*13*2))
        buffer.seek(0)
        self.assertEqual(len(read_pcm(buffer, max_seconds=30)[1]), 8000*13*2)

    def test_vad_preroll_keeps_first_word_once_and_bounds_audio(self):
        buffer = SpeechBuffer(pre_bytes=6, max_bytes=10)
        buffer.feed(b'xx'); buffer.feed(b'first')
        buffer.begin(); buffer.feed(b'next'); buffer.feed(b'discard')
        self.assertEqual(buffer.finish(), b'xfirstnext')
        buffer.reset()
        self.assertEqual(buffer.finish(), b'')
        self.assertEqual(buffer.history, b'')

    def test_tamil_decoder_budget_is_extended_but_bounded(self):
        self.assertEqual(tamil_sample_count(32000), 160000)
        self.assertEqual(tamil_sample_count(240000), 448000)

    def test_tamil_gets_full_second_pass_and_english_stays_fast(self):
        numpy = Mock(pad=lambda samples, padding: samples + [0]*padding[1])
        with patch('tutor.bilingual.whisper_model', return_value=Mock()), patch.dict('sys.modules', {'numpy': numpy}):
            recognizer = BilingualRecognizer()
            recognizer.decode = Mock(side_effect=[('I like cats.', 'en'), ('எனக்கு ப', 'ta'), ('எனக்கு பூனை பிடிக்கும்.', 'ta')])
            samples = [0]*32000
            self.assertEqual(recognizer.transcribe(samples), 'I like cats.')
            self.assertEqual(recognizer.decode.call_count, 1)
            self.assertEqual(recognizer.transcribe(samples), 'எனக்கு பூனை பிடிக்கும்.')
            self.assertEqual(len(recognizer.decode.call_args.args[1]), 160000)

    def test_tamil_and_mixed_text_select_correct_voices(self):
        self.assertEqual(speech_segments('Hello there.'), [('en', 'Hello there.')])
        segments = speech_segments('பூனை meow என்று சொல்லும்.')
        self.assertEqual([language for language, _ in segments], ['ta', 'en', 'ta'])
        self.assertEqual(segments[1][1], 'meow')
        self.assertTrue(has_tamil(cue('think', 'ta')))

    def test_tamil_commands_are_local_and_exact(self):
        self.assertEqual(command_for('தமிழில் பேசு.'), 'tamil')
        self.assertEqual(command_for('Speak English!'), 'english')
        self.assertEqual(command_for('நிறுத்து'), 'stop')
        self.assertEqual(command_for('படம் வேண்டாம்'), 'voice')
        self.assertIsNone(command_for('Why did she say stop?'))

    def test_recognition_from_interrupted_utterance_is_discarded(self):
        emit = Mock()
        turns = LatestUtterance(emit)
        turns.begin(); turns.submit([1, 2])
        old, samples = turns.take()
        turns.begin()
        self.assertFalse(turns.publish(old, 'obsolete answer'))
        turns.submit([3, 4])
        current, samples = turns.take()
        self.assertTrue(turns.publish(current, 'வணக்கம்'))
        self.assertEqual([call.args for call in emit.call_args_list],
                         [('speech', None), ('speech', None), ('utterance', 'வணக்கம்')])

    def test_pending_recognition_queue_never_accumulates(self):
        turns = LatestUtterance(Mock())
        turns.begin(); turns.submit([1]); turns.submit([2])
        self.assertEqual(turns.take()[1], [2])
        self.assertIsNone(turns.take())

    def test_tamil_reply_preserved_in_bounded_scene(self):
        text = 'பூனை மெதுவாக நடக்கும். அதன் பாதங்கள் மென்மையாக இருக்கும்.'
        self.assertEqual(visual_scene({'say': text, 'visual': 'ring'})['audio_cue'], text)
        with self.assertRaises(ValueError):
            visual_scene({'say': 'அ'*361, 'visual': 'ring'})

    def test_gemma_bilingual_request_is_local_and_disables_thinking(self):
        conversation = QwenConversation()
        answer = {'say': 'வணக்கம்! எப்படி இருக்கே?', 'visual': 'fall', 'points': []}
        response = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(answer)}}]}
        conversation.opener = Mock(open=Mock(return_value=io.BytesIO(json.dumps(response).encode())))
        with patch.dict('os.environ', {'TUTOR_BACKEND': 'gemma', 'TUTOR_MULTILINGUAL': '1'}):
            scene = conversation.reply('வணக்கம்', voice_only=True, language='ta')
        request = conversation.opener.open.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, 'http://127.0.0.1:8081/v1/chat/completions')
        self.assertFalse(body['chat_template_kwargs']['enable_thinking'])
        self.assertIn('Reply in simple spoken Tamil.', body['messages'][0]['content'])
        self.assertEqual(scene['render'], [{'primitive': 'audio_ring', 'color': 'green'}])


if __name__ == '__main__':
    unittest.main()
