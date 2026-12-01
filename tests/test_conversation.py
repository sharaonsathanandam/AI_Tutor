import threading
import subprocess
import unittest
from unittest.mock import Mock, patch

from tutor.duplex import Conversation, SpeechGate, command_for
from tutor.echo import conversation_devices


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.now = [0]
        self.generations, self.jobs = [], []
        def generation(text, history, voice_only, language='auto'):
            task = Mock(started=self.now[0], done=Mock(return_value=False))
            task.text, task.voice_only = text, voice_only
            self.generations.append(task)
            return task
        def speech(speaker, text, turn, active):
            job = Mock(done=threading.Event(), cancelled=threading.Event(), failed=False)
            job.cancel.side_effect = job.cancelled.set
            self.jobs.append(job)
            return job
        self.emit = Mock()
        self.conversation = Conversation(Mock(), self.emit, threading.Event(),
            clock=lambda: self.now[0], generation_factory=generation, speech_factory=speech)

    def test_barge_in_cancels_generation_and_keeps_new_utterance(self):
        self.conversation.handle('utterance', 'Tell me about the moon')
        old = self.generations[-1]
        self.conversation.handle('speech')
        old.cancel.assert_called_once()
        self.conversation.handle('utterance', 'Actually tell me about cats')
        self.assertEqual(self.generations[-1].text, 'Actually tell me about cats')
        self.assertEqual(self.conversation.history, [])

    def start_reply(self):
        self.conversation.handle('utterance', 'Hello')
        task = self.generations[-1]
        task.done.return_value = True
        task.result.return_value = {'scene': {'audio_cue': 'Hi there.', 'render': []},
                                   'history': [{'role': 'assistant', 'content': 'Hi there.'}]}
        self.conversation.tick()

    def test_interrupted_reply_is_not_remembered_as_fully_spoken(self):
        self.start_reply()
        job = self.jobs[-1]
        self.conversation.handle('speech')
        self.assertTrue(job.cancelled.is_set())
        job.done.set()
        self.conversation.tick()
        self.assertEqual(self.conversation.history, [])

    def test_completed_reply_is_remembered_and_voice_mode_persists(self):
        self.start_reply()
        self.jobs[-1].done.set()
        self.conversation.tick()
        self.assertEqual(len(self.conversation.history), 1)
        self.conversation.handle('utterance', 'just talk')
        self.conversation.handle('utterance', 'I like cats')
        self.assertTrue(self.generations[-1].voice_only)
        self.conversation.handle('utterance', 'show pictures')
        self.assertFalse(self.conversation.voice_only)

    def test_stop_stays_listening_but_sleep_exits_after_goodbye(self):
        self.conversation.handle('utterance', 'stop')
        self.assertFalse(self.conversation.finished)
        self.conversation.handle('utterance', 'go to sleep')
        self.jobs[-1].done.set()
        self.conversation.tick()
        self.assertTrue(self.conversation.finished)

    def test_partial_speech_triggers_once_and_final_preserves_words(self):
        send = Mock()
        gate = SpeechGate(send)
        gate.update('wait')
        send.assert_not_called()
        gate.update('wait')
        gate.update('wait tell me')
        gate.update('wait tell me about cats', True)
        self.assertEqual([c.args for c in send.call_args_list],
            [('speech', None), ('utterance', 'wait tell me about cats')])

    def test_barge_in_requires_matched_echo_source_and_sink(self):
        with patch('tutor.echo.pactl', side_effect=['Tutor_Echo_Mic', 'HDMI-Playback']):
            self.assertFalse(conversation_devices('Tutor_USB_Mic', None)[2])
        with patch('tutor.echo.pactl', side_effect=['Tutor_Echo_Mic', 'Tutor_Echo_Speaker']):
            self.assertEqual(conversation_devices('Tutor_USB_Mic', None),
                             ('Tutor_Echo_Mic', 'Tutor_Echo_Speaker', True))
        self.assertEqual(command_for('No pictures.'), 'voice')

    def test_audio_server_timeout_falls_back_to_turn_taking(self):
        with patch('tutor.echo.pactl', side_effect=subprocess.TimeoutExpired('pactl', 4)):
            self.assertEqual(conversation_devices('Tutor_USB_Mic', None),
                             ('Tutor_USB_Mic', None, False))


if __name__ == '__main__':
    unittest.main()
