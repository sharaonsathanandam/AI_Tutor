"""Opt-in synthetic Live/DB check on the Pi; no mic, speaker or retained test rows."""
import argparse
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import sys
from types import SimpleNamespace

# Run from a staged checkout or the deployed project root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tutor.audio import pcm_level
from tutor.image_guide import ImageDrawingGuide as DrawingGuide
from tutor.image_store import ImageLessonStore as DrawingStore
from tutor.image_lessons import ImageLessonPipeline
from tutor.live import live_config, receive_turns
from tutor.safety import LivePermission, read_api_key


async def check(args):
    permission = LivePermission(True, args.allow_billable_api, args.model, 900)
    permission.require()
    from google import genai
    from google.genai import types
    import psycopg
    conn = psycopg.connect(host='/var/run/postgresql', dbname='drawing_guide', user='tutor_app')
    conn.execute('SELECT 1')  # Outer transaction is always rolled back.
    conn.execute('DELETE FROM drawings.image_attempts WHERE lesson_id IN (SELECT id FROM drawings.image_lessons WHERE object_key=%s)', (args.object,))
    conn.execute('DELETE FROM drawings.image_lessons WHERE object_key=%s', (args.object,))
    class TestStore(DrawingStore):
        @contextmanager
        def connection(self):
            with conn.transaction():
                yield conn
    guide = DrawingGuide(TestStore())
    client = genai.Client(api_key=read_api_key(permission, args.env_file))
    guide.pipeline = ImageLessonPipeline(client, guide.store)
    if args.lesson_file:
        approved = json.loads(args.lesson_file.read_text())['lesson']
        guide.store.begin_image(args.object, guide.pipeline.version, approved)
    metrics = {'audio_bytes': 0, 'max_audio_level': 0, 'pictures': 0, 'creates': 0,
               'reused': 0, 'steps': [], 'errors': 0}
    finished = asyncio.Event()
    base_audio = 0
    predicate = lambda: True
    class Audio:
        async def enqueue(self, data, turn):
            metrics['audio_bytes'] += len(data)
            metrics['max_audio_level'] = max(metrics['max_audio_level'], pcm_level(data))
        async def interrupt(self): pass
    def emit(kind, value, turn=0):
        if kind == 'drawing_image':
            metrics['pictures'] += 1
        if kind == 'turn_end' and metrics['audio_bytes'] > base_audio and predicate():
            finished.set()
    def response(**kwargs):
        result = kwargs['response']
        if kwargs['name'] == 'drawing_guide':
            if result.get('status') == 'waiting_for_confirmation' and result.get('reused') is False: metrics['creates'] += 1
            if result.get('reused'): metrics['reused'] += 1
            if 'step' in result: metrics['steps'].append(result['step'])
            if 'error' in result: metrics['errors'] += 1
            print('DRAWING_CHECK_TOOL '+json.dumps({key: result[key] for key in
                ('status', 'step', 'total_steps', 'reused', 'error') if key in result}), flush=True)
        return types.FunctionResponse(**kwargs)
    try:
        async with client.aio.live.connect(model=permission.model, config=live_config()) as session:
            reader = asyncio.create_task(receive_turns(session, Audio(), emit,
                SimpleNamespace(FunctionResponse=response), drawing=guide))
            async def ask(text, until):
                nonlocal base_audio, predicate
                base_audio, predicate = metrics['audio_bytes'], until
                finished.clear()
                # Text input lacks input_audio_transcription. Feed the same synthetic
                # user turn into the local fresh-input guard explicitly.
                guide.note_input(text)
                await session.send_client_content(turns=types.Content(role='user',
                    parts=[types.Part(text=text)]), turn_complete=True)
                waiter = asyncio.create_task(finished.wait())
                try:
                    done, _ = await asyncio.wait([reader, waiter], timeout=270,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if reader in done: reader.result()
                    if waiter not in done: raise TimeoutError('Drawing response timed out')
                finally:
                    waiter.cancel()
                    await asyncio.gather(waiter, return_exceptions=True)
            try:
                await ask(f'Help me draw a very simple {args.object} on paper with easy curves and standing lines, one or two strokes per step.', lambda: guide.active)
                assert guide.completed == 0
                assert metrics['creates'] == (0 if args.lesson_file else 1), 'Unexpected generation/cache path'
                original = guide.plan
                await ask('Not yet. I need a little more time.', lambda: True)
                assert guide.completed == 0
                count = len(guide.plan['steps'])
                for index in range(count):
                    await ask("I'm done.", lambda index=index: guide.completed == index+1)
                    assert guide.completed == index+1
                assert not guide.active
                await ask(f'Please help me draw the same {args.object} again from the beginning.', lambda: guide.active and guide.completed == 0)
                assert guide.plan == original and metrics['reused'] >= 1
                assert metrics['max_audio_level'] > .001
                print('DRAWING_CHECK_PASS '+json.dumps(metrics), flush=True)
            finally:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
    finally:
        await client.aio.aclose()
        conn.rollback()
        conn.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-billable-api', action='store_true')
    parser.add_argument('--object', default='butterfly')
    parser.add_argument('--lesson-file', type=Path)
    parser.add_argument('--model', required=True)
    parser.add_argument('--env-file', type=Path, required=True)
    args = parser.parse_args()
    try:
        asyncio.run(asyncio.wait_for(check(args), 880))
    except Exception as error:
        print('DRAWING_CHECK_ERROR '+type(error).__name__, flush=True)
        raise SystemExit(1)
