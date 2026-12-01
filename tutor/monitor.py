"""Bounded local diagnostics. No conversation text, audio, images or credentials."""
import argparse
from contextvars import ContextVar
from contextlib import contextmanager
from collections import Counter
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import shutil
import subprocess
import time
from uuid import uuid4

FIELDS = {'session', 'model', 'stage', 'reason', 'error_type', 'code', 'elapsed_s',
          'turn', 'playback_s', 'audio_chunks', 'interruptions', 'turns', 'queue_chunks',
          'queue_peak', 'load_1m', 'memory_available_mb', 'disk_free_mb', 'temperature_c',
          'service', 'restarts', 'alerts', 'waiting_reply', 'drawing_busy', 'wait_s',
          'operation', 'operation_id', 'duration_s', 'status', 'approved', 'failed_checks',
          'input_tokens', 'output_tokens', 'total_tokens', 'playing', 'since_last_transcript_s',
          'finish_reason', 'tool', 'action'}
_logger = None
current_trace = ContextVar('tutor_trace', default=None)


def error_code(error):
    code = getattr(error, 'code', None)
    if not isinstance(code, int):
        code = getattr(getattr(error, 'rcvd', None), 'code', None)
    return code if isinstance(code, int) else None


def operation_event(event, **fields):
    trace = current_trace.get()
    if trace:
        return trace.event(event, **fields)
    return record(event, **fields)


@contextmanager
def operation(name, model=None):
    identifier, started = uuid4().hex[:12], time.monotonic()
    operation_event('operation_started', operation=name, operation_id=identifier, model=model)
    try:
        yield
    except Exception as error:
        operation_event('operation_failed', operation=name, operation_id=identifier, model=model,
                        duration_s=round(time.monotonic()-started, 3),
                        error_type=type(error).__name__, code=error_code(error))
        raise
    else:
        operation_event('operation_finished', operation=name, operation_id=identifier, model=model,
                        duration_s=round(time.monotonic()-started, 3))


def root():
    return Path(os.environ.get('TUTOR_MONITOR_DIR', '/var/lib/orangepi-tutor/monitor'))


def record(event, **fields):
    global _logger
    item = {'time': datetime.now(timezone.utc).isoformat(), 'event': event}
    item.update({key: value for key, value in fields.items() if key in FIELDS and
                 isinstance(value, (str, int, float, bool, type(None)))})
    line = json.dumps(item, separators=(',', ':'))
    try:
        if _logger is None:
            directory = root()
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Separate files for the app and health timer avoid cross-process rotation races.
            name = 'health' if event == 'device_health' else 'sessions'
            handler = RotatingFileHandler(directory/(name+'.jsonl'), maxBytes=2_000_000, backupCount=4)
            handler.setFormatter(logging.Formatter('%(message)s'))
            _logger = logging.Logger('tutor-diagnostics')
            _logger.addHandler(handler)
        _logger.info(line)
    except (OSError, ValueError):
        # Monitoring must not terminate the child's session if storage is unavailable.
        pass
    if event != 'session_heartbeat' and event != 'device_health':
        print('TUTOR_EVENT '+line, flush=True)
    return item


class SessionTrace:
    def __init__(self, model):
        self.session = uuid4().hex[:12]
        self.start = time.monotonic()
        self.reason = 'unexpected_end'
        self.stage = 'startup'
        self.chunks = self.interruptions = self.turns = self.queue_peak = 0
        record('session_started', session=self.session, model=model)

    def event(self, event, **fields):
        return record(event, session=self.session, elapsed_s=round(time.monotonic()-self.start, 2), **fields)

    def observe(self, kind, turn):
        if kind == 'level': self.chunks += 1
        elif kind == 'audio_start': self.event('playback_started', turn=turn)
        elif kind == 'audio_idle': self.event('playback_drained', turn=turn)
        elif kind == 'interrupt':
            self.interruptions += 1
            self.event('interrupted', turn=turn)
        elif kind == 'turn_end':
            self.turns += 1
            self.event('turn_complete', turn=turn)
        elif kind == 'review_started': self.event('drawing_started')
        elif kind == 'review_finished': self.event('drawing_finished')

    def error(self, error):
        self.event('session_error', stage=self.stage, error_type=type(error).__name__,
                   code=error_code(error))

    def finish(self):
        self.event('session_ended', reason=self.reason, audio_chunks=self.chunks,
                   interruptions=self.interruptions, turns=self.turns, queue_peak=self.queue_peak)


def health():
    values = {'load_1m': round(os.getloadavg()[0], 2),
              'disk_free_mb': shutil.disk_usage('/').free//1048576}
    try:
        mem = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
        values['memory_available_mb'] = int(mem['MemAvailable'].split()[0])//1024
    except (OSError, ValueError, KeyError): pass
    temperatures = []
    for path in Path('/sys/class/thermal').glob('thermal_zone*/temp'):
        try: temperatures.append(float(path.read_text())/1000)
        except (OSError, ValueError): pass
    if temperatures: values['temperature_c'] = round(max(temperatures), 1)
    try:
        result = subprocess.run(['systemctl', 'show', 'orangepi-tutor', '-p', 'ActiveState', '-p', 'NRestarts'],
                                capture_output=True, text=True, timeout=3, check=True)
        props = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
        values.update(service=props.get('ActiveState', 'unknown'), restarts=int(props.get('NRestarts', 0)))
    except (OSError, ValueError, subprocess.SubprocessError): values['service'] = 'unknown'
    alerts = []
    if values['service'] != 'active': alerts.append('service_not_active')
    if values.get('restarts', 0): alerts.append('service_restarted')
    if values.get('memory_available_mb', 1000) < 250: alerts.append('low_memory')
    if values['disk_free_mb'] < 500: alerts.append('low_disk')
    if values.get('temperature_c', 0) >= 85: alerts.append('high_temperature')
    values['alerts'] = ','.join(alerts)
    return values


def recent():
    events = []
    for path in root().glob('sessions.jsonl*'):
        try:
            with path.open() as stream:
                for line in stream:
                    try: events.append(json.loads(line))
                    except ValueError: continue
        except OSError: pass
    return sorted(events, key=lambda item: item.get('time', ''))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--health', action='store_true', help='Record one device-health sample')
    parser.add_argument('--follow', action='store_true', help='Follow live session events')
    args = parser.parse_args()
    if args.health:
        print(json.dumps(record('device_health', **health())))
        return
    events = recent()
    print(json.dumps({'device': health(),
        'end_reasons': dict(Counter(item.get('reason') for item in events if item.get('event') == 'session_ended')),
        'recent_sessions': [item for item in events if item.get('event') in ('session_started','session_error','session_ended')][-20:]}, indent=2))
    if args.follow:
        subprocess.run(['tail', '-n', '0', '-F', str(root()/'sessions.jsonl')], check=False)


if __name__ == '__main__': main()
