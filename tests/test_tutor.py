import asyncio
import json
import math
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from tutor.protocol import Scene, parse_scene, tool_declaration
from tutor.engine import Engine, center
from tutor.demos import DEMOS, demo_payload
from tutor.safety import LivePermission, LiveDisabled, read_api_key
from tutor.app import Timeline
from tutor.live import run_live, receive_turns, live_config
from tutor.audio import PulseAudio, pcm_level


class ProtocolTests(unittest.TestCase):
    def test_every_demo_valid_and_bounded_throughout_timeline(self):
        for index, demo in enumerate(DEMOS):
            with self.subTest(demo=demo["name"]):
                scene = parse_scene(demo_payload(index))
                self.assertEqual(scene.rejected, [])
                engine = Engine()
                engine.load(scene)
                for ms in range(0,16000,100):
                    frame = engine.frame(ms)
                    self.assertFalse(frame.ring and demo["render"][0]["primitive"] != "audio_ring")
                    self.assertLessEqual(len(frame.particles),240)
                    for x,y in frame.particles:
                        self.assertTrue(0 <= x <= 640 and 0 <= y <= 480)

    def test_rejects_code_unknown_fields_nonfinite_and_bad_coordinates(self):
        invalid = [None, [], "{bad", {"render": "eval('x')"},
            {"render":[{"primitive":"exec", "code":"raise Exception()"}]},
            {"render":[{"primitive":"draw_path", "id":"p", "points":[[1,2],[-1,3]]}]},
            {"render":[{"primitive":"draw_circle", "id":"c", "x":float('nan'),"y":20,"radius":10}]},
            {"render":[{"primitive":"draw_circle", "id":"c", "x":True,"y":20,"radius":10}]},
            {"render":[{"primitive":"focus_text", "text":"Hi", "url":"https://example.com"}]}]
        for item in invalid:
            with self.subTest(item=item):
                self.assertTrue(parse_scene(item).fallback)

    def test_limits_and_orphaned_objects(self):
        for item in (
            {"render":[{"primitive":"particle_field","count":241}]},
            {"render":[{"primitive":"draw_path","id":"x","points":[[1,2]]*16}]},
            {"render":[{"primitive":"audio_ring"}]*65},
            {"render":[{"primitive":"translate_object","id":"missing","move_x":4,"duration_ms":100}]},
            {"render":[{"primitive":"focus_text","text":"x"*25}]},
        ):
            self.assertTrue(parse_scene(item).fallback)

    def test_discards_bad_shape_but_preserves_valid_one(self):
        scene = parse_scene({"render":[{"primitive":"draw_circle","id":"ok","x":100,"y":100,"radius":20},
                                      {"primitive":"draw_circle","id":"bad","x":-100,"y":100,"radius":20}]})
        engine = Engine(); engine.load(scene)
        frame = engine.frame(0)
        self.assertEqual(set(frame.shapes), {"ok"})
        self.assertTrue(frame.ring)

    def test_fuzzed_payloads_never_crash_parser_or_engine(self):
        rng = random.Random(91)
        values = [None, False, 3, "bad", [], {}, float("inf"), -999999, [1], [1,2], "#zzzzzz"]
        for _ in range(800):
            item = {"primitive": rng.choice(["draw_path","draw_circle","translate_object","particle_field",None,{}]),
                    rng.choice(["points","id","x","radius","count"]): rng.choice(values)}
            engine=Engine(); engine.load(parse_scene({"render":[item]}))
            engine.frame(rng.randrange(60000))


class EngineTests(unittest.TestCase):
    def test_lerp_and_hold_final_position(self):
        engine=Engine()
        engine.load(parse_scene({"render":[{"primitive":"draw_circle","id":"c","x":100,"y":100,"radius":10},
            {"primitive":"translate_object","id":"c","move_x":200,"start_ms":500,"duration_ms":1000}]}))
        self.assertEqual(center(engine.frame(0).shapes["c"].points), (100,100))
        self.assertEqual(center(engine.frame(1000).shapes["c"].points), (200,100))
        self.assertEqual(center(engine.frame(5000).shapes["c"].points), (300,100))

    def test_partial_path_reveal(self):
        engine=Engine()
        engine.load(parse_scene({"render":[{"primitive":"draw_path","id":"p","points":[[100,100],[300,100],[300,300]],"duration_ms":1000}]}))
        self.assertEqual(engine.frame(250).shapes["p"].points[-1], (200,100))

    def test_runtime_out_of_bounds_falls_back(self):
        engine=Engine()
        engine.load(parse_scene({"render":[{"primitive":"draw_circle","id":"c","x":600,"y":100,"radius":10},
            {"primitive":"translate_object","id":"c","move_x":100,"duration_ms":1000}]}))
        frame=engine.frame(1000)
        self.assertFalse(frame.shapes)
        self.assertTrue(frame.ring)

    def test_rotation_and_scale_about_center(self):
        engine=Engine()
        engine.load(parse_scene({"render":[{"primitive":"draw_line","id":"p","points":[[200,240],[400,240]]},
            {"primitive":"rotate_object","id":"p","angle_deg":90,"duration_ms":1000},
            {"primitive":"scale_object","id":"p","factor":.5,"start_ms":1000,"duration_ms":1000}]}))
        points=engine.frame(2000).shapes["p"].points
        self.assertAlmostEqual(points[0][0],300)
        self.assertAlmostEqual(points[0][1],190)


class CostGateTests(unittest.TestCase):
    def test_unlimited_sessions_still_require_live_permission(self):
        for seconds in (0, 10, 120, 300, 301, 3600):
            LivePermission(True, True, 'test-only', seconds).require()
        for permission in (LivePermission(True, False, 'test-only', 0),
                           LivePermission(False, True, 'test-only', 0),
                           LivePermission(True, True, '', 0)):
            with self.assertRaises(LiveDisabled):
                permission.require()
        for seconds in (-1, 1, 3601):
            with self.assertRaises(LiveDisabled):
                LivePermission(True, True, 'test-only', seconds).require()

    def test_key_not_read_without_both_live_permissions(self):
        for permission in (LivePermission(), LivePermission(True,False,"model"), LivePermission(False,True,"model")):
            with patch.object(Path,"read_text",side_effect=AssertionError("key was read")):
                with self.assertRaises(LiveDisabled):
                    read_api_key(permission,Path(".env"))

    def test_live_disabled_before_audio_or_client_creation(self):
        factory, audio = Mock(), Mock()
        with self.assertRaises(LiveDisabled):
            asyncio.run(run_live(LivePermission(),Path(".env"),Mock(),threading.Event(),client_factory=factory,audio_factory=audio))
        factory.assert_not_called(); audio.assert_not_called()

    def test_offline_guard_blocks_external_sockets_in_fresh_process(self):
        code = "from tutor.safety import install_offline_network_guard; import socket; install_offline_network_guard(); socket.create_connection(('generativelanguage.googleapis.com',443))"
        result=subprocess.run([sys.executable,"-c",code],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Offline mode blocks external network access",result.stderr)

    def test_key_reader_does_not_execute_env_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"settings.env"
            path.write_text("unrelated=secret\napi_key='literal-$(never-execute)'\n")
            self.assertEqual(read_api_key(LivePermission(True,True,"test-model"),path), "literal-$(never-execute)")


class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_microphone_prevents_any_client_creation(self):
        audio=Mock(validate=AsyncMock(side_effect=RuntimeError("monitor source")))
        factory=Mock()
        with self.assertRaises(RuntimeError):
            await run_live(LivePermission(True,True,"model"),Path("not-used"),Mock(),threading.Event(),client_factory=factory,audio_factory=Mock(return_value=audio))
        factory.assert_not_called()

    async def test_tool_audio_and_interruption_with_fake_stream(self):
        class Finished(Exception): pass
        batches=[[
            SimpleNamespace(tool_call=SimpleNamespace(function_calls=[SimpleNamespace(name="vector_canvas",id="call-1",args={"render":[{"primitive":"focus_text","text":"0"}]})])),
            SimpleNamespace(data=b"\x00\x00"*20),
            SimpleNamespace(server_content=SimpleNamespace(interrupted=True)),
        ]]
        async def receive():
            if not batches: raise Finished()
            for message in batches.pop(0): yield message
        session=SimpleNamespace(receive=receive,send_tool_response=AsyncMock())
        audio=SimpleNamespace(enqueue=AsyncMock(),interrupt=AsyncMock())
        emitted=[]
        types=SimpleNamespace(FunctionResponse=lambda **kw:kw)
        with self.assertRaises(Finished):
            await receive_turns(session,audio,lambda *event:emitted.append(event),types)
        self.assertTrue(any(event[0] == 'scene' for event in emitted))
        self.assertIn(('progress', 'Preparing picture', 1), emitted)
        self.assertIn(('progress', 'Waiting for speech', 1), emitted)
        self.assertEqual(emitted[-1][0],"interrupt")
        audio.interrupt.assert_awaited_once()
        audio.enqueue.assert_awaited_once()
        response=session.send_tool_response.await_args.kwargs["function_responses"][0]
        self.assertEqual(response["id"],"call-1")
        self.assertEqual(response["response"]["accepted"],1)

    async def test_audio_interruption_flushes_pending_pcm(self):
        audio=PulseAudio(Mock())
        await audio.enqueue(b"\x00\x00"*2000,1)
        self.assertGreater(audio.queue.qsize(),0)
        await audio.interrupt()
        self.assertEqual(audio.queue.qsize(),0)
        self.assertEqual(audio.generation,1)
        self.assertEqual(pcm_level(b"\x00\x00"*200),0)

    async def test_actual_sdk_accepts_local_configuration_without_connecting(self):
        try:
            from google.genai import types
        except ImportError:
            self.skipTest("optional Google SDK not installed")
        config=types.LiveConnectConfig(**live_config())
        self.assertEqual(config.tools[0].function_declarations[0].name,"vector_canvas")


class TimelineTests(unittest.TestCase):
    def test_long_wait_stays_visible_until_audio_or_interruption(self):
        timeline = Timeline()
        timeline.event('status', 'Listening', 0, 0)
        timeline.event('user_activity', None, 0, 1)
        self.assertEqual(timeline.activity(1.2), ('Hearing you', False, 0))
        self.assertEqual(timeline.activity(21), ('Waiting for reply', True, 20))
        self.assertEqual(timeline.face_state(21), 'thinking')
        timeline.event('progress', 'Waiting for speech', 1, 22)
        self.assertEqual(timeline.activity(23), ('Waiting for speech', True, 22))
        timeline.event('audio_start', {'time': 24}, 1, 24)
        self.assertFalse(timeline.activity(24)[1])
        timeline.event('user_activity', None, 0, 25)
        timeline.event('interrupt', None, 2, 25)
        timeline.event('progress', 'Waiting for speech', 1, 26)
        self.assertEqual(timeline.activity(26), ('Listening', False, 0))

    def test_new_question_and_failure_clear_old_progress(self):
        timeline = Timeline()
        timeline.event('status', 'Listening', 0, 0)
        timeline.event('progress', 'Waiting for speech', 1, 1)
        self.assertEqual(timeline.activity(3), ('Waiting for speech', True, 2))
        timeline.event('user_activity', None, 0, 4)
        self.assertEqual(timeline.activity(5), ('Waiting for reply', True, 1))
        timeline.event('stopped', 'Conversation unavailable', 0, 6)
        self.assertEqual(timeline.activity(7), ('Conversation unavailable', False, 0))

    def test_face_follows_user_activity_playback_and_interruption(self):
        timeline = Timeline()
        self.assertEqual(timeline.face_state(0), 'connecting')
        timeline.event('status', 'Listening', 0, 1)
        timeline.event('user_activity', None, 0, 2)
        self.assertEqual(timeline.face_state(2.1), 'listening')
        self.assertEqual(timeline.face_state(3), 'thinking')
        timeline.event('audio_start', {'time': 4}, 1, 4)
        timeline.event('level', .3, 1, 4)
        self.assertEqual(timeline.face_state(4), 'speaking')
        timeline.event('audio_idle', None, 1, 5)
        self.assertEqual(timeline.level, 0)
        self.assertEqual(timeline.face_state(5), 'listening')
        timeline.event('level', .3, 1, 6)
        timeline.event('interrupt', None, 2, 6)
        self.assertEqual(timeline.face_state(6), 'listening')

    def test_future_scene_does_not_replace_current_audio_visuals_early(self):
        timeline=Timeline()
        first=parse_scene({"render":[{"primitive":"focus_text","text":"1"}]})
        second=parse_scene({"render":[{"primitive":"focus_text","text":"2"}]})
        timeline.event("scene",first,1,0)
        timeline.event("audio_start",{"time":1},1,1)
        timeline.event("scene",second,2,2)
        self.assertEqual(timeline.engine.frame(0).text,"1")
        timeline.event("audio_start",{"time":4},2,4)
        self.assertEqual(timeline.engine.frame(0).text,"2")
        self.assertEqual(timeline.anchor,4)

    def test_audio_start_is_timeline_anchor_and_interrupt_clears_scene(self):
        timeline=Timeline()
        scene=parse_scene({"render":[{"primitive":"focus_text","text":"0"}]})
        timeline.event("scene",scene,1,10)
        self.assertIsNone(timeline.anchor)
        timeline.event("audio_start",{"time":12},1,11)
        self.assertEqual(timeline.anchor,12)
        timeline.event("interrupt",None,2,13)
        self.assertFalse(timeline.engine.scene.commands)
        timeline.event("scene",scene,1,14)
        self.assertFalse(timeline.engine.scene.commands)


class RenderTests(unittest.TestCase):
    def test_learning_sketch_takes_priority_over_fallback_face(self):
        from tutor.render import Renderer
        renderer = Renderer()
        engine = Engine()
        engine.load(parse_scene({'render': [
            {'primitive': 'draw_circle', 'id': 'ball', 'x': 320, 'y': 240, 'radius': 30},
            {'primitive': 'unknown'}]}))
        with patch.object(renderer.face, 'draw') as face:
            renderer.draw(engine.frame(0))
            face.assert_not_called()
            engine.load(Scene())
            renderer.draw(engine.frame(0))
            face.assert_called_once()

    def test_warm_screen_and_no_reading_captions_even_for_bright_model_colors(self):
        import pygame
        from tutor.render import Renderer, BACKGROUND
        renderer = Renderer()
        engine = Engine()
        for tint in ("#FFFFFF", "#0000FF", "#FF00FF", "white", "blue"):
            engine.load(parse_scene({"render":[{"primitive":"draw_circle", "id":"ball",
                         "x":320,"y":240,"radius":100,"color":tint,"fill":True}]}))
            frame = engine.frame(0)
            surface = renderer.draw(frame, cue="A long explanation must not appear", title="Big heading")
            pixels = pygame.image.tostring(surface, "RGB")
            self.assertEqual(surface.get_at((0,0)), pygame.Color(BACKGROUND))
            self.assertEqual(pixels, pygame.image.tostring(renderer.draw(frame), "RGB"))
            for i in range(0,len(pixels),3):
                red, green, blue = pixels[i:i+3]
                self.assertLessEqual(max(red,green,blue),200)
                self.assertLessEqual(blue,min(red,green))

    def test_sentences_and_long_focus_words_fall_back_to_ring(self):
        for text in ("read this", "gravity", "cat dog", "a b", ""):
            scene = parse_scene({"render":[{"primitive":"focus_text","text":text}]})
            self.assertTrue(scene.fallback)
        self.assertFalse(parse_scene({"render":[{"primitive":"focus_text","text":"cat"}]}).fallback)

    def test_all_demos_render_without_display_audio_or_network(self):
        os.environ.setdefault("SDL_VIDEODRIVER","dummy")
        os.environ.setdefault("SDL_AUDIODRIVER","dummy")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT","1")
        import pygame
        from tutor.render import Renderer
        renderer=Renderer()
        engine=Engine()
        for i in range(len(DEMOS)):
            scene=parse_scene(demo_payload(i)); engine.load(scene)
            surface=renderer.draw(engine.frame(3500),cue=scene.audio_cue,title=DEMOS[i]["name"])
            self.assertEqual(surface.get_size(),(640,480))


if __name__ == "__main__":
    unittest.main()
