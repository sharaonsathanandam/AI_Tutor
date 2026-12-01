import asyncio
from pathlib import Path
import threading
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

from tutor.idle import ReplyTimer
from tutor.live import receive_turns, run_live
from tutor.safety import LivePermission


class ReplyTimerTests(unittest.TestCase):
    def test_visuals_do_not_extend_a_missing_audio_deadline(self):
        now = [0]
        timer = ReplyTimer(clock=lambda: now[0])
        timer.request()
        now[0] = 29
        timer.visual()
        self.assertFalse(timer.expired())
        now[0] = 30
        self.assertTrue(timer.expired())
        timer.received_audio()
        timer.visual()  # A late picture after speech is not an unanswered question.
        self.assertFalse(timer.pending)
        timer.request()  # The next question gets its own bounded deadline.
        self.assertTrue(timer.pending)


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    async def test_visual_only_result_requests_spoken_continuation(self):
        class Finished(Exception): pass
        batches = [[Obj(tool_call=Obj(function_calls=[Obj(name='show_visual', id='rain',
                      args={'name': 'rain'})]), server_content=Obj(turn_complete=True))],
                   [Obj(data=b'\0\0', server_content=Obj(turn_complete=True))]]
        async def receive():
            if not batches: raise Finished()
            for message in batches.pop(0): yield message
        session = Obj(receive=receive, send_tool_response=AsyncMock())
        audio = Obj(enqueue=AsyncMock())
        with self.assertRaises(Finished):
            await receive_turns(session, audio, Mock(), Obj(FunctionResponse=lambda **kw: kw))
        response = session.send_tool_response.call_args.kwargs['function_responses'][0]
        self.assertEqual(response['scheduling'], 'WHEN_IDLE')
        self.assertTrue(response['response']['spoken_answer_needed'])
        audio.enqueue.assert_awaited_once()

    async def test_pending_reply_times_out_explicitly_instead_of_idle_farewell(self):
        now = [0]
        timer = ReplyTimer(clock=lambda: now[0])
        idle = Mock(expired=Mock(return_value=True))
        emit = Mock()
        async def pending(*args): await asyncio.Future()
        async def receive(session, audio, session_emit, *args):
            session_emit('progress', 'Google heard speech', 1)
            session_emit('scene', Obj(), 1)
            now[0] = 29
            await asyncio.sleep(.01)
            idle.expired.assert_not_called()
            now[0] = 30
            await asyncio.Future()
        class Context:
            async def __aenter__(self): return Obj()
            async def __aexit__(self, *args): pass
        client = Obj(aio=Obj(live=Obj(connect=Mock(return_value=Context())), aclose=AsyncMock()))
        audio = Obj(validate=AsyncMock(), capture=AsyncMock(side_effect=pending),
                    playback=AsyncMock(side_effect=pending), close=AsyncMock())
        with patch('tutor.live.IdleTimer', return_value=idle), \
             patch('tutor.live.ReplyTimer', return_value=timer), \
             patch('tutor.live.read_api_key', return_value='fake-local-only'), \
             patch('tutor.live.receive_turns', side_effect=receive):
            await run_live(LivePermission(True, True, 'test-only'), Path('unused'), emit,
                threading.Event(), client_factory=Mock(return_value=client),
                types_module=Obj(Blob=Mock()), audio_factory=Mock(return_value=audio))
        notices = [call.args[1] for call in emit.call_args_list if call.args[0] == 'session_notice']
        self.assertEqual(notices, ['response_timeout'])
        audio.close.assert_awaited_once()
        client.aio.aclose.assert_awaited_once()
