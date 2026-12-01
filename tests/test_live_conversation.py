import asyncio
from pathlib import Path
import threading
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

from tutor.app import Timeline
from tutor.audio import AudioBufferOverflow, PulseAudio, SpeakerPlaybackError
from tutor.live import live_config, receive_turns, run_live
from tutor.live_controls import LiveControls
from tutor.idle import IdleTimer
from tutor.protocol import parse_scene
from tutor.safety import LivePermission


class ControlsTests(unittest.TestCase):
    def test_split_sleep_transcription_and_tamil_marks(self):
        control = LiveControls()
        self.assertIsNone(control.transcript('Go to'))
        self.assertEqual(control.transcript(' sleep.'), 'sleep')
        self.assertEqual(control.transcript('தூங்கு!'), 'sleep')
        self.assertEqual(control.transcript('படம் வேண்டாம்.'), 'voice_only')
        self.assertEqual(control.transcript('படம் காட்டு'), 'visuals')

    def test_sleep_story_is_not_a_command(self):
        control = LiveControls()
        self.assertIsNone(control.transcript('Why do cats go to sleep?', True))
        self.assertIsNone(control.transcript('Do not go to sleep.', True))
        self.assertIsNone(control.transcript('Tell me a story about sleep.', True))
        self.assertEqual(control.transcript('Just talk.', True), 'voice_only')

    def test_voice_only_clear_also_discards_pending_pictures(self):
        timeline = Timeline()
        scene = parse_scene({'render': [{'primitive': 'focus_text', 'text': 'cat'}]})
        timeline.event('scene', scene, 1, 0)
        timeline.event('audio_start', {'time': 0}, 1, 0)
        timeline.event('scene', scene, 2, 0)
        timeline.event('clear_visual', None, 1, 0)
        self.assertFalse(timeline.pending)
        self.assertTrue(timeline.engine.frame(0).ring)

    def test_bilingual_speech_and_optional_canvas_configuration(self):
        config = live_config()
        self.assertIn('English and Tamil', config['system_instruction'])
        self.assertEqual(config['speech_config']['voice_config']['prebuilt_voice_config']['voice_name'], 'Aoede')
        self.assertNotIn('thinking_config', config)
        self.assertEqual([t['behavior'] for t in config['tools'][0]['function_declarations']],
                         ['NON_BLOCKING', 'BLOCKING', 'NON_BLOCKING', 'NON_BLOCKING'])


class Finished(Exception):
    pass


def fake_session(batches):
    async def receive():
        if not batches:
            raise Finished()
        for message in batches.pop(0):
            yield message
    return Obj(receive=receive, send_tool_response=AsyncMock())


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_reports_observed_stages_without_question_text(self):
        session = fake_session([[Obj(server_content=Obj(input_transcription=Obj(text='private question'))),
            Obj(tool_call=Obj(function_calls=[Obj(name='vector_canvas', id='c1',
                args={'render': []})])), Obj(data=b'\0\0')]])
        emit = Mock()
        with self.assertRaises(Finished):
            await receive_turns(session, Obj(enqueue=AsyncMock(), interrupt=AsyncMock()),
                emit, Obj(FunctionResponse=lambda **kw: kw))
        stages = [call.args[1] for call in emit.call_args_list if call.args[0] == 'progress']
        self.assertEqual(stages, ['Google heard speech', 'Preparing picture',
                                  'Waiting for speech', 'Reply audio received'])

    async def test_full_playback_queue_never_blocks_interruption_receiver(self):
        audio = PulseAudio(Mock())
        audio.queue = asyncio.Queue(maxsize=1)
        await audio.enqueue(b'\0\0', 1)
        with self.assertRaises(AudioBufferOverflow):
            await asyncio.wait_for(audio.enqueue(b'\0\0', 1), .1)
        self.assertEqual(audio.queue_peak, 1)
        await audio.interrupt()
        self.assertTrue(audio.queue.empty())

    async def test_speech_only_multiple_turns_do_not_need_visual_tool(self):
        session = fake_session([
            [Obj(data=b'\0\0', server_content=Obj(turn_complete=True))],
            [Obj(data=b'\0\0', server_content=Obj(turn_complete=True))]])
        audio = Obj(enqueue=AsyncMock(), interrupt=AsyncMock())
        with self.assertRaises(Finished):
            await receive_turns(session, audio, Mock(), Obj(), LiveControls())
        self.assertEqual([c.args[1] for c in audio.enqueue.await_args_list], [1, 2])
        session.send_tool_response.assert_not_awaited()

    async def test_sleep_closes_before_any_new_reply_audio(self):
        control = LiveControls()
        session = fake_session([[Obj(server_content=Obj(input_transcription=Obj(text='Go to sleep.')),
                                    data=b'\0\0')]])
        audio = Obj(enqueue=AsyncMock(), interrupt=AsyncMock())
        await receive_turns(session, audio, Mock(), Obj(), control)
        self.assertEqual(control.reason, 'sleep')
        audio.interrupt.assert_awaited_once()
        audio.enqueue.assert_not_awaited()

    async def test_interruption_processes_input_but_discards_cancelled_audio(self):
        control = LiveControls()
        session = fake_session([[Obj(server_content=Obj(interrupted=True,
            input_transcription=Obj(text='Go to sleep.')), data=b'\0\0')]])
        audio = Obj(enqueue=AsyncMock(), interrupt=AsyncMock())
        await receive_turns(session, audio, Mock(), Obj(), control)
        self.assertEqual(control.reason, 'sleep')
        audio.enqueue.assert_not_awaited()

    async def test_voice_only_blocks_subsequent_model_drawings(self):
        control = LiveControls()
        session = fake_session([[Obj(server_content=Obj(input_transcription=Obj(text='Just talk.'))),
            Obj(tool_call=Obj(function_calls=[Obj(name='vector_canvas', id='c1',
                args={'render': [{'primitive': 'focus_text', 'text': 'cat'}]})]))]])
        emit = Mock()
        with self.assertRaises(Finished):
            await receive_turns(session, Obj(enqueue=AsyncMock(), interrupt=AsyncMock()),
                                emit, Obj(FunctionResponse=lambda **kw: kw), control)
        scenes = [c.args[1] for c in emit.call_args_list if c.args[0] == 'scene']
        self.assertTrue(control.voice_only)
        self.assertTrue(scenes[0].fallback)
        self.assertFalse(scenes[0].commands)

    async def test_model_can_end_session_with_control_tool(self):
        control = LiveControls()
        session = fake_session([[Obj(tool_call=Obj(function_calls=[Obj(name='conversation_control',
            id='end', args={'action': 'sleep'})]))]])
        audio = Obj(enqueue=AsyncMock(), interrupt=AsyncMock())
        await receive_turns(session, audio, Mock(), Obj(), control)
        self.assertEqual(control.reason, 'sleep')
        audio.interrupt.assert_awaited_once()


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_speaker_failure_records_component_and_still_cleans_up(self):
        async def pending(*args): await asyncio.Future()
        class Context:
            async def __aenter__(self): return Obj()
            async def __aexit__(self, *args): pass
        client = Obj(aio=Obj(live=Obj(connect=Mock(return_value=Context())), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=pending),
                    playback=AsyncMock(side_effect=SpeakerPlaybackError('private error detail')),
                    close=AsyncMock())
        with patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.receive_turns', side_effect=pending), \
             patch('tutor.monitor.record') as record:
            with self.assertRaises(SpeakerPlaybackError):
                await run_live(LivePermission(True, True, 'test-only'), Path('unused'), Mock(), threading.Event(),
                    client_factory=Mock(return_value=client), types_module=Obj(Blob=Mock()),
                    audio_factory=Mock(return_value=audio))
        error = next(c.kwargs for c in record.call_args_list if c.args[0] == 'session_error')
        end = next(c.kwargs for c in record.call_args_list if c.args[0] == 'session_ended')
        self.assertEqual(error['stage'], 'speaker_playback')
        self.assertEqual(error['error_type'], 'SpeakerPlaybackError')
        self.assertEqual(end['reason'], 'error')
        self.assertNotIn('private error detail', str(record.call_args_list))
        audio.close.assert_awaited_once()
        client.aio.aclose.assert_awaited_once()

    async def test_one_hour_limit_closes_session_and_plays_limit_notice(self):
        async def pending(*args):
            await asyncio.Future()
        class Context:
            async def __aenter__(self): return Obj()
            async def __aexit__(self, *args): pass
        connect = Mock(return_value=Context())
        client = Obj(aio=Obj(live=Obj(connect=connect), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=pending),
                    playback=AsyncMock(side_effect=pending), close=AsyncMock())
        emit = Mock()
        real_wait_for = asyncio.wait_for
        async def accelerated_wait_for(awaitable, timeout):
            # Exercise actual timeout/cancellation without a one-hour test wait.
            return await real_wait_for(awaitable, .05 if timeout == 3600 else timeout)
        with patch('tutor.live.IdleTimer', return_value=Mock(expired=Mock(return_value=False))), \
             patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.receive_turns', side_effect=pending), \
             patch('tutor.live.asyncio.wait_for', side_effect=accelerated_wait_for) as wait_for:
            await run_live(LivePermission(True, True, 'test-only', 3600), Path('unused'), emit,
                threading.Event(), client_factory=Mock(return_value=client),
                types_module=Obj(Blob=Mock()), audio_factory=Mock(return_value=audio))
        self.assertEqual(wait_for.call_args_list[0].kwargs['timeout'], 3600)
        connect.assert_called_once()
        audio.capture.assert_awaited_once()
        audio.close.assert_awaited_once()
        client.aio.aclose.assert_awaited_once()
        self.assertIn(('session_notice', 'limit', 0), [call.args for call in emit.call_args_list])

    async def test_sleep_closes_microphone_client_and_does_not_reconnect(self):
        async def pending(*args):
            await asyncio.Future()
        session = fake_session([[Obj(server_content=Obj(input_transcription=Obj(text='Goodbye.'))) ]])
        closed = Mock()
        class Context:
            async def __aenter__(self): return session
            async def __aexit__(self, *args): closed()
        connect = Mock(return_value=Context())
        client = Obj(aio=Obj(live=Obj(connect=connect), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=pending),
            playback=AsyncMock(side_effect=pending), close=AsyncMock(), interrupt=AsyncMock())
        emit = Mock()
        with patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.asyncio.wait_for', wraps=asyncio.wait_for) as wait_for:
            await run_live(LivePermission(True, True, 'test-only', 0), Path('unused'), emit, threading.Event(),
                client_factory=Mock(return_value=client), types_module=Obj(Blob=Mock()),
                audio_factory=Mock(return_value=audio))
        self.assertIsNone(wait_for.call_args_list[0].kwargs['timeout'])
        self.assertEqual(wait_for.call_args_list[1].args[1], 20)  # Handshake still bounded.
        connect.assert_called_once()
        closed.assert_called_once()
        audio.close.assert_awaited_once()
        client.aio.aclose.assert_awaited_once()
        self.assertIn(('session_notice', 'sleep', 0), [c.args for c in emit.call_args_list])

    async def test_long_story_stays_open_until_30_seconds_after_last_playback(self):
        now = [0.0]
        timer = IdleTimer(30, clock=lambda: now[0])
        emit = Mock()
        async def pending(*args): await asyncio.Future()
        async def receive(session, audio, session_emit, *args):
            session_emit('audio_start', {'time': 0}, 1)
            # Simulate two minutes of playback, with watchdog checks in between.
            for seconds in range(0, 121, 20):
                now[0] = seconds
                session_emit('level', .5, 1)
                await asyncio.sleep(.12)
            session_emit('audio_idle', None, 1)
            now[0] = 149
            await asyncio.sleep(.12)
            self.assertNotIn(('session_notice', 'idle', 0), [c.args for c in emit.call_args_list])
            now[0] = 150
            await asyncio.Future()
        class Context:
            async def __aenter__(self): return Obj()
            async def __aexit__(self, *args): pass
        client = Obj(aio=Obj(live=Obj(connect=Mock(return_value=Context())), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=pending),
                    playback=AsyncMock(side_effect=pending), close=AsyncMock())
        with patch('tutor.live.IdleTimer', return_value=timer), \
             patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.receive_turns', side_effect=receive):
            await asyncio.wait_for(run_live(LivePermission(True, True, 'test-only'), Path('unused'), emit, threading.Event(),
                client_factory=Mock(return_value=client), types_module=Obj(Blob=Mock()),
                audio_factory=Mock(return_value=audio)), 3)
        self.assertEqual(now[0], 150)
        self.assertIn(('session_notice', 'idle', 0), [c.args for c in emit.call_args_list])
        audio.close.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()

class TimingDiagnosticTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_transcripts_do_not_erase_first_reply_latency(self):
        async def pending(*args): await asyncio.Future()
        stop = threading.Event()
        async def receive(session, audio, emit, *args):
            emit('progress', 'Google heard speech', 1)
            await asyncio.sleep(.06)
            emit('progress', 'Google heard speech', 1)
            emit('progress', 'Reply audio received', 1)
            stop.set()
            await asyncio.Future()
        class Context:
            async def __aenter__(self): return Obj()
            async def __aexit__(self, *args): pass
        client = Obj(aio=Obj(live=Obj(connect=Mock(return_value=Context())), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=pending),
                    playback=AsyncMock(side_effect=pending), close=AsyncMock())
        with patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.receive_turns', side_effect=receive), \
             patch('tutor.monitor.record') as record:
            await run_live(LivePermission(True, True, 'test-only'), Path('unused'), Mock(), stop,
                client_factory=Mock(return_value=client), types_module=Obj(Blob=Mock()),
                audio_factory=Mock(return_value=audio))
        reply = next(c.kwargs for c in record.call_args_list if c.args[0]=='reply_audio_received')
        self.assertGreaterEqual(reply['wait_s'], .05)
        self.assertLess(reply['since_last_transcript_s'], reply['wait_s'])

    async def test_inner_transport_timeout_is_not_reported_as_one_hour_limit(self):
        from tutor.live import LiveTransportTimeout
        async def pending(*args): await asyncio.Future()
        class Context:
            async def __aenter__(self): return Obj()
            async def __aexit__(self, *args): pass
        client = Obj(aio=Obj(live=Obj(connect=Mock(return_value=Context())), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=asyncio.TimeoutError),
                    playback=AsyncMock(side_effect=pending), close=AsyncMock())
        emit = Mock()
        with patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.receive_turns', side_effect=pending), \
             patch('tutor.monitor.record') as record:
            with self.assertRaises(LiveTransportTimeout):
                await run_live(LivePermission(True, True, 'test-only', 3600), Path('unused'), emit, threading.Event(),
                    client_factory=Mock(return_value=client), types_module=Obj(Blob=Mock()),
                    audio_factory=Mock(return_value=audio))
        end = next(c.kwargs for c in record.call_args_list if c.args[0]=='session_ended')
        self.assertEqual(end['reason'], 'error')
        self.assertNotIn(('session_notice','limit',0), [c.args for c in emit.call_args_list])
