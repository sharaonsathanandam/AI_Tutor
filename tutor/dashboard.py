"""Read-only LAN view of Libby's bounded diagnostics; separate from the audio app."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time

from .monitor import FIELDS, root


def read_events(prefix, limit=5000):
    events = []
    for path in root().glob(prefix+'.jsonl*'):
        try:
            with path.open('rb') as stream:
                size = stream.seek(0, 2)
                stream.seek(max(0, size-2_000_000))
                if size > 2_000_000: stream.readline()
                for line in stream:
                    try:
                        item = json.loads(line)
                        if not isinstance(item, dict) or not isinstance(item.get('event'), str) or not isinstance(item.get('time'), str): continue
                        events.append({k: v for k, v in item.items()
                            if k in FIELDS | {'time', 'event'} and isinstance(v, (str, int, float, bool, type(None)))})
                    except (ValueError, UnicodeError): pass
        except OSError: pass
    return sorted(events, key=lambda e: e.get('time', ''))[-limit:]


def age(event):
    try:
        return max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(event['time'])).total_seconds())
    except (KeyError, TypeError, ValueError): return None


def snapshot():
    events, health = read_events('sessions'), read_events('health', 1)
    sessions = list(dict.fromkeys(e['session'] for e in reversed(events) if e.get('session')))[:30]
    latest = [e for e in events if sessions and e.get('session') == sessions[0]]
    active = {}
    for event in latest:
        identifier = event.get('operation_id')
        if event['event'] == 'operation_started': active[identifier] = event
        elif event['event'] in ('operation_completed', 'operation_finished', 'operation_failed'): active.pop(identifier, None)
        elif event['event'] == 'session_ended': active.clear()
    beat = next((e for e in reversed(latest) if e['event'] == 'session_heartbeat'), None)
    ended = next((e for e in reversed(latest) if e['event'] == 'session_ended'), None)
    state = 'Awaiting wake word'
    if latest and not ended:
        if beat is None or age(beat) > 15: state = 'No recent heartbeat / connecting'
        elif active: state = 'Preparing drawing'
        elif beat.get('playing'): state = 'Playing reply'
        elif beat.get('waiting_reply'): state = 'Waiting for Gemini audio'
        elif beat.get('drawing_busy'): state = 'Preparing drawing'
        else: state = 'Listening'
    device = health[-1] if health else {}
    if device.get('service') not in (None, 'active'): state = 'App '+device['service']
    models = {}
    for event in events:
        if event['event'] == 'session_started': models['voice'] = event.get('model')
        elif event['event'] == 'model_config': models[event['operation']] = event.get('model')
    return {'time': datetime.now(timezone.utc).isoformat(), 'state': state,
            'health': device, 'health_age_s': age(device), 'session': sessions[0] if sessions else None,
            'sessions': sessions, 'models': models, 'active_operations': list(active.values()),
            'end_reasons': dict(Counter(e.get('reason', 'unknown') for e in events if e['event']=='session_ended')),
            'events': events[-1000:]}


class Store:
    def __init__(self):
        self.lock, self.updated, self.value = threading.Lock(), 0, None

    def get(self):
        with self.lock:
            if self.value is None or time.monotonic()-self.updated >= 1:
                self.value, self.updated = snapshot(), time.monotonic()
            return self.value


def metrics(data):
    # Gauges describe the retained log window; rotation can reduce these values.
    lines = ['# TYPE libby_service_active gauge',
             'libby_service_active '+str(int(data['health'].get('service') == 'active'))]
    for field in ('temperature_c', 'memory_available_mb', 'disk_free_mb', 'load_1m', 'restarts'):
        value = data['health'].get(field)
        if isinstance(value, (float, int)):
            lines.extend([f'# TYPE libby_{field} gauge', f'libby_{field} {value}'])
    for reason, count in data['end_reasons'].items():
        label = json.dumps(reason, ensure_ascii=True)
        lines.append(f'libby_retained_session_endings{{reason={label}}} {count}')
    lines.append('libby_retained_errors '+str(sum(e['event'] in ('session_error', 'operation_failed') for e in data['events'])))
    return '\n'.join(lines)+'\n'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/':
            content = Path(__file__).with_name('dashboard.html').read_bytes()
            content_type = 'text/html; charset=utf-8'
        elif path == '/api/status':
            content = json.dumps(self.server.store.get(), allow_nan=False).encode()
            content_type = 'application/json'
        elif path == '/metrics':
            content = metrics(self.server.store.get()).encode()
            content_type = 'text/plain; version=0.0.4; charset=utf-8'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args): pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address):
        super().__init__(address, Handler)
        self.store = Store()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8091)
    args = parser.parse_args()
    with Server((args.host, args.port)) as server:
        server.serve_forever()


if __name__ == '__main__': main()
