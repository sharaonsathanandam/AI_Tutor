import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from tutor.engine import Engine
from tutor.protocol import parse_scene
from tutor.qwen import QwenConversation, VISUALS, visual_scene
from tutor.app import wifi_monitor
from wifi_setup.display import setup_allowed


class OfflineTests(unittest.TestCase):
    def test_disconnected_wifi_does_not_hide_offline_tutor_without_voice_request(self):
        for requested, expected in (("0", False), ("100", True)):
            state = {}
            stop = Mock(is_set=Mock(side_effect=[False, True]))
            opener = Mock(open=Mock(return_value=io.BytesIO(b'{"hotspot":true,"connected":false}')))
            with patch('tutor.app.urllib.request.build_opener', return_value=opener), \
                 patch('tutor.app.Path.read_text', return_value=requested), \
                 patch('tutor.app.time.time', return_value=50):
                wifi_monitor(stop, state, offline=True)
            self.assertEqual(state['needs_setup'], expected)
            with patch('wifi_setup.display.Path.exists', return_value=True), \
                 patch('wifi_setup.display.Path.read_text', return_value=requested), \
                 patch('wifi_setup.display.time.time', return_value=50):
                self.assertEqual(setup_allowed(Path('/unused')), expected)

    def test_visuals_remain_bounded_and_dynamic_speech_is_preserved(self):
        for visual in VISUALS:
            payload = visual_scene({"say": "Let us look together.", "visual": visual, "points": []})
            self.assertEqual(payload["audio_cue"], "Let us look together.")
            scene = parse_scene(payload)
            self.assertFalse(scene.rejected)
            engine = Engine(); engine.load(scene)
            for ms in (0, 2500, 7000, 15000):
                for shape in engine.frame(ms).shapes.values():
                    self.assertTrue(all(0 <= x <= 640 and 0 <= y <= 480 for x, y in shape.points))

    def test_invalid_sketch_falls_back_and_code_fields_are_rejected(self):
        payload = visual_scene({"say": "Let us think.", "visual": "sketch", "points": [[-9, 3]]})
        self.assertEqual(payload["render"][0]["primitive"], "audio_ring")
        with self.assertRaises(ValueError):
            visual_scene({"say": "Hi", "code": "print('unsafe')"})
        with self.assertRaises(ValueError):
            visual_scene({"say": "x" * 181})

    def test_loopback_only_bounded_history_and_truncated_reply_rejection(self):
        conversation = QwenConversation()
        requests = []
        def opened(request, timeout):
            requests.append(request)
            return io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps({"say": "Gravity pulls down.", "visual": "fall", "points": []})}}]}).encode())
        conversation.opener = Mock(open=Mock(side_effect=opened))
        for _ in range(5):
            conversation.reply("Why does a ball fall?")
        self.assertLessEqual(len(conversation.history), 6)
        self.assertTrue(all(r.full_url == "http://127.0.0.1:8081/v1/chat/completions" for r in requests))
        self.assertLessEqual(len(json.loads(requests[-1].data)["messages"]), 6)
        conversation.opener.open.side_effect = lambda *a, **k: io.BytesIO(b'{"choices":[{"finish_reason":"length"}]}')
        with self.assertRaises(ValueError):
            conversation.reply("Hello")

    def test_voice_only_enforced_even_when_model_selects_illustration(self):
        conversation = QwenConversation()
        response = {"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"say": "Gravity pulls down.", "visual": "fall", "points": []})}}]}
        conversation.opener = Mock(open=Mock(return_value=io.BytesIO(json.dumps(response).encode())))
        payload = conversation.reply("Why does a ball fall?", voice_only=True)
        self.assertEqual(payload['render'], [{'primitive': 'audio_ring', 'color': 'green'}])
        self.assertEqual(payload['audio_cue'], 'Gravity pulls down.')


if __name__ == "__main__":
    unittest.main()
