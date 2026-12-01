"""Opt-in fresh Live/cloud butterfly test with timing and rendered evidence; DB rollback."""
import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tutor.drawing_guide import DrawingGuide
from tutor.drawing_store import DrawingStore
from tutor.drawing_vision import GeminiReviewer, render_images
from tutor.live import live_config, receive_turns
from tutor.safety import LivePermission, read_api_key

async def run(args):
    from google import genai
    from google.genai import types
    import psycopg
    import pygame
    from tutor.engine import Engine
    from tutor.protocol import Scene
    from tutor.render import draw_shapes
    permission = LivePermission(True, args.allow_billable_api, 'gemini-3.8-live', 180)
    permission.require()
    output = args.output
    output.mkdir(parents=True, exist_ok=False)
    report = {'started_utc': datetime.now(timezone.utc).isoformat(),
              'generator': permission.model, 'reviewer': 'gemini-3.8-flash',
              'prompt': args.prompt,
              'candidates': [], 'events': [], 'audio_bytes': 0, 'first_step_shown': False}
    conn = psycopg.connect(host='/var/run/postgresql', dbname='drawing_guide', user='tutor_app')
    conn.execute('SELECT 1')
    conn.execute("UPDATE drawings.lessons SET reusable=false WHERE object_key='butterfly'")
    class Store(DrawingStore):
        @contextmanager
        def connection(self):
            with conn.transaction():
                yield conn
    client = genai.Client(api_key=read_api_key(permission, args.env_file))
    started = None
    done = asyncio.Event()
    loop = asyncio.get_running_loop()
    def elapsed():
        return round(time.monotonic()-started, 3) if started else 0
    class Reviewer(GeminiReviewer):
        def _chat(self, *params):
            begin = time.monotonic()
            result = super()._chat(*params)
            self.current['stages'].append({'seconds': round(time.monotonic()-begin, 3), 'response': result})
            return result
        def review(self, key, plan, **kwargs):
            index = len(report['candidates'])+1
            item = {'candidate': index, 'plan_ready_at_seconds': elapsed(), 'stages': [], 'plan': plan}
            self.current = item
            report['candidates'].append(item)
            engine = Engine()
            engine.load(Scene(commands=[c for s in plan['steps'] for c in s['additions']]))
            begin = time.monotonic()
            surface = pygame.Surface((640,480))
            draw_shapes(surface, engine.frame(0))
            pygame.image.save(surface, str(output/f'candidate-{index}.png'))
            _, sheet = render_images(plan, 320)
            (output/f'candidate-{index}-steps.png').write_bytes(sheet)
            item['evidence_render_seconds'] = round(time.monotonic()-begin, 3)
            begin = time.monotonic()
            try:
                result = super().review(key, plan, **kwargs)
                item['review'] = result
                return result
            finally:
                item['review_wall_seconds'] = round(time.monotonic()-begin, 3)
                item['review_finished_at_seconds'] = elapsed()
                (output/'report.json').write_text(json.dumps(report, indent=2))
    guide = DrawingGuide(Store(), reviewer=Reviewer(client))
    class Audio:
        async def enqueue(self, data, turn): report['audio_bytes'] += len(data)
        async def interrupt(self): pass
    def emit(kind, value, turn=0):
        if kind == 'drawing_scene':
            report['first_step_shown'] = True
            report['first_step_at_seconds'] = elapsed()
    def response(**kwargs):
        result = kwargs['response']
        if kwargs['name'] == 'drawing_guide':
            report['events'].append({'at_seconds': elapsed(), 'result': result})
            print(json.dumps({'at_seconds':elapsed(), 'status':result.get('status'), 'error':result.get('error')}), flush=True)
            terminal = (result.get('status') in ('waiting_for_confirmation', 'review_unavailable')
                        or (result.get('status') == 'revision_required' and guide.preview_count >= 3)
                        or 'limit reached' in result.get('error', '').lower())
            if terminal:
                report['total_seconds'] = elapsed()
                report['outcome'] = result.get('status', 'error')
                loop.call_soon_threadsafe(done.set)
        return types.FunctionResponse(**kwargs)
    reader = None
    try:
        async with client.aio.live.connect(model=permission.model, config=live_config()) as session:
            reader = asyncio.create_task(receive_turns(session, Audio(), emit,
                SimpleNamespace(FunctionResponse=response), drawing=guide))
            started = time.monotonic()
            guide.note_input(report['prompt'])
            await session.send_client_content(turns=types.Content(role='user', parts=[types.Part(text=report['prompt'])]), turn_complete=True)
            waiter = asyncio.create_task(done.wait())
            try:
                completed, _ = await asyncio.wait([reader, waiter], timeout=125, return_when=asyncio.FIRST_COMPLETED)
                if reader in completed: reader.result()
                if waiter not in completed: report['outcome'] = 'test_timeout'
            finally:
                waiter.cancel()
                await asyncio.gather(waiter, return_exceptions=True)
    except Exception as error:
        report['error_type'] = type(error).__name__
    finally:
        if reader:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        report.setdefault('total_seconds', elapsed())
        report['review_total_seconds'] = round(sum(c['review_wall_seconds'] for c in report['candidates']), 3)
        report['evidence_render_total_seconds'] = round(sum(c['evidence_render_seconds'] for c in report['candidates']), 3)
        report['generation_and_live_overhead_seconds'] = round(report['total_seconds']-report['review_total_seconds']-report['evidence_render_total_seconds'], 3)
        conn.rollback()
        conn.close()
        report['database_rolled_back'] = True
        await client.aio.aclose()
        client.close()
        (output/'report.json').write_text(json.dumps(report, indent=2))
        print('REPORT '+json.dumps({k:v for k,v in report.items() if k not in ('candidates','events')}), flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-billable-api', action='store_true')
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prompt', default='Help me draw a very simple butterfly on paper with easy curves and standing lines, one or two strokes per step.')
    asyncio.run(run(parser.parse_args()))
