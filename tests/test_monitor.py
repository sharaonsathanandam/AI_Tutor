import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tutor import monitor


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict('os.environ', TUTOR_MONITOR_DIR=self.temp.name)
        self.env.start()
        self.old_logger = monitor._logger
        monitor._logger = None
        self.output = patch('sys.stdout', new_callable=io.StringIO)
        self.output.start()

    def tearDown(self):
        if monitor._logger:
            for handler in monitor._logger.handlers:
                handler.close()
        monitor._logger = self.old_logger
        self.output.stop()
        self.env.stop()
        self.temp.cleanup()

    def test_persists_session_reason_and_filters_sensitive_payloads(self):
        trace = monitor.SessionTrace('test-model')
        trace.observe('level', 1)
        trace.observe('interrupt', 1)
        trace.reason = 'idle'
        trace.finish()
        monitor.record('diagnostic', transcript='private question', audio=b'secret', api_key='secret')
        raw = (Path(self.temp.name)/'sessions.jsonl').read_text()
        self.assertNotIn('private question', raw)
        self.assertNotIn('secret', raw)
        events = [json.loads(line) for line in raw.splitlines()]
        end = next(e for e in events if e['event'] == 'session_ended')
        self.assertEqual(end['reason'], 'idle')
        self.assertEqual(end['audio_chunks'], 1)
        self.assertEqual(end['interruptions'], 1)
        self.assertEqual(end['session'], events[0]['session'])

    def test_error_contains_class_and_code_but_not_exception_message(self):
        trace = monitor.SessionTrace('test-model')
        error = RuntimeError('SECRET conversation or API URL')
        error.code = 429
        trace.stage = 'server_receive'
        trace.error(error)
        event = monitor.recent()[-1]
        self.assertEqual(event['stage'], 'server_receive')
        self.assertEqual(event['code'], 429)
        self.assertEqual(event['error_type'], 'RuntimeError')
        self.assertNotIn('SECRET', json.dumps(event))

    def test_storage_failure_does_not_break_conversation(self):
        with patch.object(Path, 'mkdir', side_effect=OSError('disk full')):
            trace = monitor.SessionTrace('test-model')
            trace.finish()

    def test_files_are_bounded_and_health_is_separate(self):
        monitor.record('device_health', service='active')
        handler = monitor._logger.handlers[0]
        self.assertEqual(handler.maxBytes, 2_000_000)
        self.assertEqual(handler.backupCount, 4)
        self.assertTrue((Path(self.temp.name)/'health.jsonl').exists())
        self.assertFalse((Path(self.temp.name)/'sessions.jsonl').exists())

    def test_health_detects_stopped_service(self):
        from types import SimpleNamespace
        with patch('tutor.monitor.subprocess.run', return_value=SimpleNamespace(stdout='ActiveState=failed\nNRestarts=3\n')):
            result = monitor.health()
        self.assertIn('service_not_active', result['alerts'])
        self.assertIn('service_restarted', result['alerts'])
        self.assertEqual(result['restarts'], 3)

class CorrelationTests(unittest.IsolatedAsyncioTestCase):
    async def test_operation_in_worker_inherits_session_and_failure_code(self):
        import asyncio
        trace = monitor.SessionTrace('test')
        token = monitor.current_trace.set(trace)
        error = RuntimeError('SECRET API response')
        error.code = 503
        def work():
            with monitor.operation('review', 'test-model'):
                raise error
        try:
            with patch('tutor.monitor.record') as record:
                with self.assertRaises(RuntimeError):
                    await asyncio.to_thread(work)
            calls = record.call_args_list
            self.assertEqual(calls[-1].args[0], 'operation_failed')
            self.assertEqual(calls[-1].kwargs['session'], trace.session)
            self.assertEqual(calls[-1].kwargs['code'], 503)
            self.assertNotIn('SECRET', str(calls))
        finally:
            monitor.current_trace.reset(token)
