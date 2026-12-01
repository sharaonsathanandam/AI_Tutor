import io
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from urllib.error import HTTPError

from tutor import dashboard, monitor


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict('os.environ', TUTOR_MONITOR_DIR=self.temp.name)
        self.env.start()
        self.logger = monitor._logger
        monitor._logger = None
        self.stdout = patch('sys.stdout', new_callable=io.StringIO)
        self.stdout.start()

    def tearDown(self):
        if monitor._logger:
            for handler in monitor._logger.handlers: handler.close()
        monitor._logger = self.logger
        self.stdout.stop()
        self.env.stop()
        self.temp.cleanup()

    def event(self, event, **values):
        return monitor.record(event, session='test', **values)

    def test_active_stage_is_removed_on_completion_and_session_end(self):
        self.event('session_started', model='test-live')
        self.event('session_heartbeat', playing=False)
        self.event('operation_started', operation='generate_image', operation_id='one', model='test-image')
        snap = dashboard.snapshot()
        self.assertEqual(snap['state'], 'Preparing drawing')
        self.assertEqual(snap['active_operations'][0]['model'], 'test-image')
        self.event('operation_completed', operation_id='one', duration_s=4)
        self.assertFalse(dashboard.snapshot()['active_operations'])
        self.event('operation_started', operation_id='two')
        self.event('session_ended', reason='error')
        snap = dashboard.snapshot()
        self.assertFalse(snap['active_operations'])
        self.assertEqual(snap['end_reasons'], {'error': 1})

    def test_stale_heartbeat_does_not_claim_live_listening(self):
        self.event('session_started')
        old = datetime.now(timezone.utc)-timedelta(seconds=60)
        path = Path(self.temp.name)/'sessions.jsonl'
        with path.open('a') as stream:
            stream.write(json.dumps({'event':'session_heartbeat', 'session':'test', 'time':old.isoformat()})+'\n')
        self.assertEqual(dashboard.snapshot()['state'], 'No recent heartbeat / connecting')

    def test_http_ui_json_metrics_and_no_arbitrary_file_access(self):
        self.event('session_started', model='test-live')
        self.event('session_error', error_type='ClientError', code=429, api_key='SECRET')
        self.event('session_ended', reason='error')
        with dashboard.Server(('127.0.0.1', 0)) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = 'http://127.0.0.1:'+str(server.server_port)
            try:
                with urlopen(base+'/') as response:
                    self.assertIn('Live operations', response.read().decode())
                with urlopen(base+'/api/status') as response:
                    raw = response.read().decode()
                    self.assertNotIn('SECRET', raw)
                    self.assertEqual(json.loads(raw)['models']['voice'], 'test-live')
                with urlopen(base+'/metrics') as response:
                    self.assertIn('libby_retained_errors 1', response.read().decode())
                with self.assertRaises(HTTPError): urlopen(base+'/../../.env')
            finally:
                server.shutdown()
                worker.join(2)

    def test_corrupt_partial_log_lines_do_not_break_dashboard(self):
        path = Path(self.temp.name)/'sessions.jsonl'
        path.write_bytes(b'not-json\n[1,2]\n{}\n{"event":')
        self.assertFalse(dashboard.snapshot()['events'])
