import asyncio
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from tutor.idle import IdleTimer
from tutor.wake_detector import phrase_matches
from tutor.safety import LivePermission
from tutor.live import run_live
from tutor.display_state import is_fullscreen


class StandbyTests(unittest.TestCase):
    def test_detects_wm_losing_fullscreen_while_sdl_still_reports_visible(self):
        pygame = SimpleNamespace(display=SimpleNamespace(get_active=lambda:True,
                                 get_wm_info=lambda:{"window":1234}))
        with patch('tutor.display_state.subprocess.run',return_value=SimpleNamespace(
                returncode=0,stdout='_NET_WM_STATE(ATOM) = _NET_WM_STATE_FOCUSED')):
            self.assertFalse(is_fullscreen(pygame))
        with patch('tutor.display_state.subprocess.run',return_value=SimpleNamespace(
                returncode=0,stdout='_NET_WM_STATE(ATOM) = _NET_WM_STATE_FULLSCREEN, _NET_WM_STATE_FOCUSED')):
            self.assertTrue(is_fullscreen(pygame))

    def test_idle_deadline_resets_only_on_activity(self):
        now=[0]
        timer=IdleTimer(30,lambda:now[0])
        now[0]=29
        self.assertFalse(timer.expired())
        timer.touch()
        now[0]=58
        self.assertFalse(timer.expired())
        now[0]=59
        self.assertTrue(timer.expired())

    def test_wake_requires_exact_phrase_and_confidence(self):
        def result(text,confidence=.99):
            return {"text":text,"result":[{"conf":confidence} for _ in text.split()]}
        self.assertTrue(phrase_matches(result("hey lib"),"Hey Lib"))
        self.assertTrue(phrase_matches(result("hey lib", .65), "Hey Lib"))
        self.assertFalse(phrase_matches(result("hey lib", .64), "Hey Lib"))
        self.assertFalse(phrase_matches(result("hey lib", .7), "Hey Lib", min_confidence=.8))
        self.assertFalse(phrase_matches({"text": "hey lib", "result": [{"conf": .99}]}, "Hey Lib"))
        self.assertFalse(phrase_matches({"text": "hey lib", "result": [{"conf": .99}, {"conf": .5}]}, "Hey Lib"))
        for data in (result("hello"),result("hey tutor"),result("hey lip"),result("hey li"),result("hey lib",.5),result("hey lib [unk]"),{}, {"text":"hey lib"}):
            self.assertFalse(phrase_matches(data,"hey lib"))

    def test_libby_is_the_default_and_requires_a_complete_confident_word(self):
        from tutor.app import arguments
        from tutor.wake import WakeListener
        self.assertEqual(arguments([]).wake_phrase, 'libby')
        self.assertEqual(WakeListener(Mock()).phrase, 'libby')
        self.assertTrue(phrase_matches({'text': 'libby', 'result': [{'conf': .65}]}, 'Libby'))
        for text, confidence in [('libby', .64), ('lib', .99), ('hey lib', .99),
                                 ('libby [unk]', .99), ('hello libby', .99)]:
            result = {'text': text, 'result': [{'conf': confidence} for _ in text.split()]}
            self.assertFalse(phrase_matches(result, 'Libby'))

    def test_even_enabled_live_mode_starts_without_opening_a_session(self):
        # Separate process also avoids changing the test runner's signal handlers.
        script='''from unittest.mock import patch
from tutor.app import main
with patch('tutor.live.run_live', side_effect=AssertionError('Premature API session')) as live:
    main(['--mode','live','--allow-billable-api','--model','test-only','--headless','--duration','.15'])
    live.assert_not_called()
'''
        result=subprocess.run([sys.executable,"-c",script],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_single_live_attempt_exits_on_failure_without_retry(self):
        script='''import os
os.environ['SDL_VIDEODRIVER']='dummy'
os.environ['SDL_AUDIODRIVER']='dummy'
from unittest.mock import Mock, patch, AsyncMock
from tutor.app import main
def listener(emit,*args):
    return Mock(start=lambda: emit('wake',None))
with patch('tutor.wake.WakeListener',side_effect=listener), \\
     patch('tutor.app.wifi_monitor'), \\
     patch('tutor.echo.conversation_devices',return_value=('mic','speaker',True)), \\
     patch('tutor.live.run_live',new=AsyncMock(side_effect=RuntimeError('test'))) as live:
    main(['--mode','live','--allow-billable-api','--model','test-only',
          '--single-live-session','--windowed','--silent'])
    live.assert_awaited_once()
'''
        result=subprocess.run([sys.executable,"-c",script],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_standby_speaks_only_after_wake_without_cloud(self):
        script='''import os
os.environ['SDL_VIDEODRIVER']='dummy'
os.environ['SDL_AUDIODRIVER']='dummy'
from unittest.mock import Mock, patch
from tutor.app import main
from tutor.narration import WAKE_REPLY
for wake in (False, True):
    narrator=Mock(level=0)
    def listener(emit,*args):
        return Mock(start=lambda: emit('wake' if wake else 'wake_ready',None))
    with patch('tutor.wake.WakeListener',side_effect=listener), \\
         patch('tutor.narration.Narrator',return_value=narrator), \\
         patch('tutor.app.wifi_monitor'), \\
         patch('tutor.live.run_live',side_effect=AssertionError('Unexpected cloud call')) as live:
        main(['--mode','standby','--windowed','--duration','.2'])
        if wake:
            narrator.speak.assert_called_once_with(WAKE_REPLY)
        else:
            narrator.speak.assert_not_called()
        narrator.close.assert_called_once()
        live.assert_not_called()
'''
        result=subprocess.run([sys.executable,"-c",script],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)


class IdleSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_inactivity_closes_audio_and_client_without_reconnect(self):
        ready=AsyncMock()
        async def pending(*args):
            ready.assert_awaited_once()
            await asyncio.Future()
        audio=SimpleNamespace(validate=AsyncMock(),capture=AsyncMock(side_effect=pending),
            playback=AsyncMock(side_effect=pending),close=AsyncMock())
        session=SimpleNamespace()
        context=SimpleNamespace()
        class Connection:
            async def __aenter__(self): return session
            async def __aexit__(self,*args): context.closed=True
        connect=Mock(return_value=Connection())
        client=SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=connect),aclose=AsyncMock()))
        emit=Mock()
        with patch('tutor.live.IdleTimer',return_value=Mock(expired=Mock(return_value=True))), \
             patch('tutor.live.read_api_key',return_value='local-fake-key'), \
             patch('tutor.live.receive_turns',side_effect=pending):
            await run_live(LivePermission(True,True,'test-only',0),Path('unused'),emit,threading.Event(),
                client_factory=Mock(return_value=client),types_module=SimpleNamespace(Blob=Mock()),
                audio_factory=Mock(return_value=audio), ready_callback=ready)
        connect.assert_called_once()
        audio.close.assert_awaited_once()
        client.aio.aclose.assert_awaited_once()
        self.assertTrue(context.closed)
        self.assertTrue(any(call.args[0]=='stopped' for call in emit.call_args_list))


if __name__=='__main__':
    unittest.main()
