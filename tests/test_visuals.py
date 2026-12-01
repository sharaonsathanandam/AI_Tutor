import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock

from tutor.app import Timeline
from tutor.engine import Engine
from tutor.live import receive_turns, live_config
from tutor.live_controls import LiveControls
from tutor.protocol import parse_scene
from tutor.visuals import NAMES, local_visual


class VisualTests(unittest.TestCase):
    def test_local_illustrations_are_valid_and_stay_inside_canvas(self):
        for name in NAMES:
            with self.subTest(name=name):
                scene = local_visual({'name': name})
                self.assertFalse(scene.rejected)
                self.assertTrue(scene.commands)
                engine = Engine()
                engine.load(scene)
                for ms in range(0, 16000, 100):
                    frame = engine.frame(ms)
                    self.assertTrue(frame.shapes)
                    self.assertFalse(frame.ring)

    def test_unrecognized_local_visual_is_rejected(self):
        for args in ({'name': 'unknown'}, {'name': 'cat', 'code': 'anything'}, {}, None):
            self.assertTrue(local_visual(args).rejected)

    def test_rain_moves_before_speech_and_does_not_restart_on_audio(self):
        timeline = Timeline()
        timeline.event('scene', local_visual({'name': 'rain'}), 1, 10)
        self.assertIsNone(timeline.anchor)
        first = timeline.engine.frame(timeline.visual_elapsed(10))
        later = timeline.engine.frame(timeline.visual_elapsed(11))
        self.assertNotEqual(first.shapes['p4'].points, later.shapes['p4'].points)
        timeline.event('audio_start', {'time': 15}, 1, 15)
        self.assertEqual(timeline.visual_elapsed(15), 5000)
        timeline.event('interrupt', None, 2, 16)
        timeline.event('scene', local_visual({'name': 'rain'}), 1, 17)
        self.assertFalse(timeline.engine.scene.commands)

    def test_late_sketch_starts_at_zero_instead_of_skipping_animation(self):
        timeline = Timeline()
        timeline.event('audio_start', {'time': 10}, 1, 10)
        timeline.event('scene', local_visual({'name': 'cat'}), 1, 18)
        self.assertEqual(timeline.visual_elapsed(18), 0)
        self.assertEqual(timeline.visual_elapsed(19), 1000)

    def test_queued_picture_is_shown_even_if_its_turn_has_no_audio(self):
        timeline = Timeline()
        timeline.event('audio_start', {'time': 1}, 1, 1)
        scene = local_visual({'name': 'cat'})
        timeline.event('scene', scene, 2, 2)
        self.assertIn(2, timeline.pending)
        timeline.event('audio_idle', None, 1, 3)
        self.assertIs(timeline.engine.scene, scene)
        self.assertEqual(timeline.visual_elapsed(4), 1000)

    def test_late_visual_progress_does_not_claim_speech_is_still_pending(self):
        timeline = Timeline()
        timeline.event('audio_start', {'time': 1}, 1, 1)
        timeline.event('audio_idle', None, 1, 3)
        timeline.event('progress', 'Preparing picture', 1, 4)
        timeline.event('scene', local_visual({'name': 'cat'}), 1, 4)
        self.assertFalse(timeline.activity(5)[1])

    def test_schema_explains_rejections(self):
        scene = parse_scene({'render': [{'primitive': 'draw_circle', 'x': 320, 'y': 240, 'radius': 20}]})
        self.assertIn('invalid object id', scene.rejected[0])
    def test_sdk_accepts_silent_results(self):
        try:
            from google.genai import types
        except ImportError:
            self.skipTest('optional Google SDK not installed')
        types.LiveConnectConfig(**live_config())
        response = types.FunctionResponse(name='show_visual', response={'accepted': 3}, scheduling='SILENT')
        self.assertEqual(response.scheduling.value, 'SILENT')


class StreamVisualTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_message_queues_audio_before_silent_visual_response(self):
        order = []
        class Finished(Exception): pass
        async def receive():
            yield Obj(data=b'\0\0', tool_call=Obj(function_calls=[
                Obj(name='show_visual', id='v1', args={'name': 'rain'})]))
            raise Finished()
        async def enqueue(*args): order.append('audio')
        async def respond(**kwargs): order.append('tool')
        session = Obj(receive=receive, send_tool_response=AsyncMock(side_effect=respond))
        audio = Obj(enqueue=AsyncMock(side_effect=enqueue), interrupt=AsyncMock())
        emit = Mock()
        with self.assertRaises(Finished):
            await receive_turns(session, audio, emit, Obj(FunctionResponse=lambda **kw: kw))
        self.assertEqual(order, ['audio', 'tool'])
        response = session.send_tool_response.call_args.kwargs['function_responses'][0]
        self.assertEqual(response['scheduling'], 'SILENT')
        self.assertGreater(response['response']['accepted'], 0)
        self.assertNotIn('Waiting for speech', [c.args[1] for c in emit.call_args_list if c.args[0] == 'progress'])

    async def test_voice_only_suppresses_local_illustrations(self):
        class Finished(Exception): pass
        async def receive():
            yield Obj(tool_call=Obj(function_calls=[Obj(name='show_visual', id='v1', args={'name': 'cat'})]))
            raise Finished()
        session = Obj(receive=receive, send_tool_response=AsyncMock())
        emit = Mock()
        controls = LiveControls()
        controls.voice_only = True
        with self.assertRaises(Finished):
            await receive_turns(session, Obj(), emit, Obj(FunctionResponse=lambda **kw: kw),
                                controls)
        self.assertFalse([c.args[1] for c in emit.call_args_list if c.args[0] == 'scene'][0].commands)

    async def test_cancellation_discards_bundled_audio(self):
        class Finished(Exception): pass
        async def receive():
            yield Obj(data=b'\0\0', tool_call_cancellation=Obj(ids=['v1']))
            raise Finished()
        audio = Obj(enqueue=AsyncMock(), interrupt=AsyncMock())
        with self.assertRaises(Finished):
            await receive_turns(Obj(receive=receive), audio, Mock(), Obj())
        audio.interrupt.assert_awaited_once()
        audio.enqueue.assert_not_awaited()
