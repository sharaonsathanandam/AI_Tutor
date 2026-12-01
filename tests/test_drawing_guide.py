import asyncio
import copy
import os
from contextlib import contextmanager
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import AsyncMock, Mock

from tutor.app import Timeline
from tutor.drawing_guide import DrawingGuide, object_key, validate_plan
from tutor.drawing_store import DrawingStore, StorageUnavailable
from tutor.live import receive_turns
from tutor.protocol import InvalidPayload
from tutor.protocol import Scene


PLAN = {'steps': [
    {'instruction': 'Draw a big circle for the face.', 'additions': [
        {'primitive': 'draw_circle', 'id': 'face', 'x': 320, 'y': 240, 'radius': 90}]},
    {'instruction': 'Add two small circles for eyes.', 'additions': [
        {'primitive': 'draw_circle', 'id': 'left', 'x': 285, 'y': 220, 'radius': 6},
        {'primitive': 'draw_circle', 'id': 'right', 'x': 355, 'y': 220, 'radius': 6}]},
    {'instruction': 'Add a little smile.', 'additions': [
        {'primitive': 'draw_path', 'id': 'smile', 'points': [[290, 270], [320, 285], [350, 270]]}]}]}


class MemoryStore:
    def __init__(self):
        self.plans, self.attempts, self.reads = {}, {}, []
        self.fail = False

    def lookup(self, key):
        self.reads.append(key)
        return copy.deepcopy(self.plans.get(key))

    def begin(self, key, plan=None, resume=False):
        if plan is not None:
            self.plans.setdefault(key, copy.deepcopy(plan))
        for identifier, attempt in reversed(list(self.attempts.items())):
            if resume and attempt['key'] == key and attempt['status'] != 'completed':
                attempt['status'] = 'active'
                return copy.deepcopy(self.plans[key]), identifier, attempt['completed']
        identifier = str(len(self.attempts)+1)
        self.attempts[identifier] = {'key': key, 'completed': 0, 'status': 'active'}
        return copy.deepcopy(self.plans[key]), identifier, 0

    def advance(self, identifier, expected):
        if self.fail:
            raise StorageUnavailable()
        attempt = self.attempts[identifier]
        assert expected == attempt['completed']
        attempt['completed'] += 1
        if attempt['completed'] == len(self.plans[attempt['key']]['steps']):
            attempt['status'] = 'completed'
        return attempt['completed']

    def pause(self, identifier):
        self.attempts[identifier]['status'] = 'paused'


class GuideTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.guide = DrawingGuide(self.store)
        self.emit = Mock()

    def call(self, **kwargs):
        return self.guide.handle(kwargs, self.emit, 1)

    def start(self):
        self.assertEqual(self.call(action='lookup', object=' A Cat ')['status'], 'needs_plan')
        preview = self.call(action='preview', object='cat', plan=PLAN)
        return self.call(action='create', object='cat', review_token=preview['review_token'])

    def confirm(self, text='I finished it!'):
        self.guide.note_input(text)
        return self.call(action='confirm', confirmed=True, step_token=self.guide.step_token)

    def test_lookup_before_generation_and_reuses_identical_saved_instructions(self):
        self.assertIn('error', self.call(action='create', object='cat', plan=PLAN))

        first = self.start()
        second = self.call(action='lookup', object='CAT')
        self.assertTrue(second['reused'])
        self.assertEqual(first['instruction'], second['instruction'])
        self.assertEqual(self.store.reads, ['cat', 'cat'])
        self.assertIn('error', self.call(action='create', object='cat', plan=PLAN))

    def test_dynamic_preview_is_required_and_changed_plans_need_another_review(self):
        self.call(action='lookup', object='an unfamiliar object')
        self.assertIn('error', self.call(action='create', object='unfamiliar object', plan=PLAN))
        first = self.call(action='preview', object='unfamiliar object', plan=PLAN)
        self.assertEqual(first['status'], 'review_required')
        self.assertTrue(first['geometry'])
        self.assertFalse(self.store.plans)
        modified = copy.deepcopy(PLAN)
        modified['steps'][0]['instruction'] = 'Draw a smaller circle.'
        self.assertIn('error', self.call(action='create', object='unfamiliar object',
            plan=modified, review_token=first['review_token']))
        second = self.call(action='preview', object='unfamiliar object', plan=modified)
        self.assertIn('error', self.call(action='create', object='unfamiliar object', review_token=first['review_token']))
        self.assertEqual(self.call(action='create', object='unfamiliar object', review_token=second['review_token'])['step'], 1)

    def test_curve_review_reports_actual_sizes_and_detached_endpoints(self):
        from tutor.drawing_review import review_geometry
        plan = validate_plan({'steps': [
            {'instruction': 'Draw a standing line.', 'additions': [{'primitive': 'draw_line', 'id': 'body', 'points': [[320,190],[320,290]]}]},
            {'instruction': 'Add a curve.', 'additions': [{'primitive': 'draw_curve', 'id': 'curve', 'points': [[320,190],[310,150],[200,150],[320,100]]}]}]})
        curve = review_geometry(plan)[1]
        self.assertEqual(curve['endpoint_connections'][0]['gap_pixels'], 0)
        self.assertEqual(curve['endpoint_connections'][1]['gap_pixels'], 90)
        self.assertLess(curve['width'], 120)  # Actual curve never reaches its control.

    def test_confirmation_cycles_all_steps_then_completion_and_retains_final_picture(self):
        result = self.start()
        for step, count in ((1, 1), (2, 3), (3, 4)):
            self.assertEqual(result['step'], step)
            scenes = [c.args[1] for c in self.emit.call_args_list if c.args[0] == 'drawing_scene']
            self.assertEqual(len(scenes[-1].commands), count)
            if step > 1:
                self.assertEqual(scenes[-1].commands[:len(scenes[-2].commands)], scenes[-2].commands)
            result = self.confirm()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['completed_steps'], 3)
        self.assertIn('from the beginning', result['say'])
        self.assertEqual(self.store.attempts['1']['status'], 'completed')
        self.assertFalse(self.guide.active)
        self.assertIn('error', self.confirm())

    def test_silence_stale_duplicate_negative_and_help_do_not_advance(self):
        token = self.start()['step_token']
        self.assertIn('error', self.call(action='confirm', confirmed=True, step_token=token))
        for text in ('Not yet', 'Can you help me?', 'இன்னும் முடிக்கவில்லை'):
            self.assertEqual(self.confirm(text)['step'], 1)
        self.assertEqual(self.confirm('முடித்துவிட்டேன்')['step'], 2)
        self.assertIn('error', self.call(action='confirm', confirmed=True, step_token=self.guide.step_token))
        self.guide.note_input('Yes')
        self.assertIn('error', self.call(action='confirm', confirmed=True, step_token=token))
        self.assertEqual(self.guide.completed, 1)
        self.guide.end_turn()
        self.assertIn('error', self.call(action='confirm', confirmed=True, step_token=self.guide.step_token))

    def test_repeat_and_question_keep_current_step_then_resume_after_session_loss(self):
        self.start()
        self.confirm()
        self.guide.note_input('How do I make a circle?')
        self.assertEqual(self.call(action='repeat')['step'], 2)
        self.guide.pause()
        replacement = DrawingGuide(self.store)
        result = replacement.handle({'action': 'lookup', 'object': 'cat', 'resume': True}, self.emit, 2)
        self.assertEqual(result['step'], 2)
        self.assertEqual(len(self.store.attempts), 1)

    def test_db_write_failure_does_not_show_next_step_or_lose_progress(self):
        self.start()
        self.emit.reset_mock()
        self.store.fail = True
        result = self.confirm()
        self.assertIn('storage is unavailable', result['error'])
        self.assertEqual(self.guide.completed, 0)
        self.emit.assert_not_called()
        self.store.fail = False
        self.assertEqual(self.confirm()['step'], 2)

    def test_drawing_time_is_longer_but_bounded_and_no_repeat_extension(self):
        now = [0]
        self.guide.clock = lambda: now[0]
        self.start()
        now[0] = 31
        self.assertFalse(self.guide.quiet_expired())
        now[0] = 299
        self.call(action='repeat')
        now[0] = 300
        self.assertTrue(self.guide.quiet_expired())

    def test_invalid_whole_lesson_is_rejected_without_partial_cache(self):
        for change in ('duplicate', 'bounds', 'animation', 'empty', 'fill', 'too_many_strokes', 'complex_path'):
            plan = copy.deepcopy(PLAN)
            if change == 'duplicate': plan['steps'][1]['additions'][0]['id'] = 'face'
            if change == 'bounds': plan['steps'][0]['additions'][0]['radius'] = 200
            if change == 'animation': plan['steps'][0]['additions'][0]['start_ms'] = 10
            if change == 'empty': plan['steps'][1]['additions'] = []
            if change == 'fill': plan['steps'][0]['additions'][0]['fill'] = True
            if change == 'too_many_strokes':
                plan['steps'][1]['additions'].append({'primitive': 'draw_circle', 'id': 'extra', 'x': 320, 'y': 200, 'radius': 5})
            if change == 'complex_path':
                plan['steps'][2]['additions'][0]['points'] = [[200+i*10, 250] for i in range(8)]
            with self.subTest(change=change), self.assertRaises(InvalidPayload):
                validate_plan(plan)
        self.assertEqual(object_key(' THE Cat '), 'cat')
        with self.assertRaises(InvalidPayload): object_key("cat'; DROP TABLE lessons;--")

    def test_picture_persists_across_reply_interruption_and_clears_on_pause(self):
        self.start()
        scene = next(c.args[1] for c in self.emit.call_args_list if c.args[0] == 'drawing_scene')
        timeline = Timeline()
        timeline.event('drawing_scene', scene, 1, 0)
        timeline.event('drawing_status', 'Drawing step 1', 1, 0)
        timeline.event('audio_start', {'time': 1}, 2, 1)
        self.assertEqual(timeline.engine.scene.commands, scene.commands)
        timeline.event('audio_idle', None, 2, 2)
        self.assertEqual(timeline.status, 'Drawing step 1')
        timeline.event('interrupt', None, 3, 3)
        self.assertEqual(timeline.engine.scene.commands, scene.commands)
        timeline.event('clear_visual', None, 3, 4)
        timeline.event('audio_start', {'time': 5}, 4, 5)
        self.assertFalse(timeline.engine.scene.commands)

    def test_another_illustration_replaces_the_completed_drawing_permanently(self):
        self.start()
        scene = next(c.args[1] for c in self.emit.call_args_list if c.args[0] == 'drawing_scene')
        timeline = Timeline()
        timeline.event('drawing_scene', scene, 1, 0)
        timeline.event('scene', Scene(), 2, 1)
        timeline.event('audio_start', {'time': 2}, 3, 2)
        self.assertIsNone(timeline.drawing_scene)
        self.assertFalse(timeline.engine.scene.commands)


class StreamGuideTests(unittest.IsolatedAsyncioTestCase):
    async def test_done_cannot_hide_or_end_an_unfinished_drawing(self):
        store = MemoryStore()
        store.plans['butterfly'] = validate_plan(PLAN)
        guide, emit = DrawingGuide(store), Mock()
        guide.handle({'action': 'lookup', 'object': 'butterfly'}, emit, 1)
        token = guide.step_token
        class Finished(Exception): pass
        async def receive():
            yield Obj(server_content=Obj(input_transcription=Obj(text="I'm done.")))
            for name, args in [('conversation_control', {'action': 'sleep'}),
                               ('conversation_control', {'action': 'voice_only'}),
                               ('drawing_guide', {'action': 'pause'}),
                               ('drawing_guide', {'action': 'confirm', 'confirmed': True, 'step_token': token})]:
                yield Obj(tool_call=Obj(function_calls=[Obj(name=name, id=name, args=args)]))
            raise Finished()
        session = Obj(receive=receive, send_tool_response=AsyncMock())
        with self.assertRaises(Finished):
            await receive_turns(session, Obj(interrupt=AsyncMock()), emit,
                                Obj(FunctionResponse=lambda **kw: kw), drawing=guide)
        results = [c.kwargs['function_responses'][0]['response'] for c in session.send_tool_response.call_args_list]
        self.assertTrue(all('error' in result for result in results[:3]))
        self.assertEqual(results[3]['step'], 2)
        self.assertTrue(guide.active)
        self.assertFalse(any(c.args[0] == 'clear_visual' for c in emit.call_args_list))

    async def test_draw_request_cannot_bypass_saved_lesson_using_canvas(self):
        class Finished(Exception): pass
        async def receive():
            yield Obj(server_content=Obj(input_transcription=Obj(text='Draw a butterfly please')))
            yield Obj(tool_call=Obj(function_calls=[Obj(name='vector_canvas', id='c1', args={'render': []})]))
            raise Finished()
        session = Obj(receive=receive, send_tool_response=AsyncMock())
        emit = Mock()
        with self.assertRaises(Finished):
            await receive_turns(session, Obj(), emit, Obj(FunctionResponse=lambda **kw: kw), drawing=DrawingGuide(MemoryStore()))
        self.assertIn('error', session.send_tool_response.call_args.kwargs['function_responses'][0]['response'])
        self.assertFalse(any(c.args[0] == 'scene' for c in emit.call_args_list))

    async def test_drawing_reply_has_speech_and_cannot_be_overwritten(self):
        store = MemoryStore()
        store.plans['cat'] = validate_plan(PLAN)
        guide = DrawingGuide(store)
        emit = Mock()
        class Finished(Exception): pass
        async def receive():
            yield Obj(server_content=Obj(input_transcription=Obj(text='Help me draw a cat')))
            yield Obj(tool_call=Obj(function_calls=[Obj(name='drawing_guide', id='d1', args={'action': 'lookup', 'object': 'cat'})]))
            yield Obj(data=b'\0\0', server_content=Obj(turn_complete=True))
            yield Obj(tool_call=Obj(function_calls=[Obj(name='show_visual', id='v1', args={'name': 'rain'})]))
            raise Finished()
        session = Obj(receive=receive, send_tool_response=AsyncMock())
        audio = Obj(enqueue=AsyncMock())
        with self.assertRaises(Finished):
            await receive_turns(session, audio, emit, Obj(FunctionResponse=lambda **kw: kw), drawing=guide)
        audio.enqueue.assert_awaited_once()
        first, second = [c.kwargs['function_responses'][0] for c in session.send_tool_response.call_args_list]
        self.assertEqual(first['response']['step'], 1)
        self.assertEqual(first['scheduling'], 'WHEN_IDLE')
        self.assertIn('error', second['response'])
        self.assertFalse(any(c.args[0] == 'scene' for c in emit.call_args_list))


@unittest.skipUnless(os.environ.get('TUTOR_TEST_POSTGRES') == '1', 'requires Pi peer-authenticated PostgreSQL')
class PostgresTests(unittest.TestCase):
    def test_cache_progress_resume_completion_and_atomic_failure(self):
        import psycopg
        from uuid import uuid4
        # Real SQL under one rollback-only transaction: no synthetic child records remain.
        conn = psycopg.connect(host='/var/run/postgresql', dbname='drawing_guide', user='tutor_app')
        class TransactionStore(DrawingStore):
            @contextmanager
            def connection(self):
                with conn.transaction():
                    yield conn
        try:
            conn.execute('SELECT 1')  # Open outer transaction before nested savepoints.
            store, key = TransactionStore(), 'test '+uuid4().hex
            self.assertIsNone(store.lookup(key))
            original = validate_plan(PLAN)
            plan, identifier, completed = store.begin(key, original)
            self.assertEqual(store.lookup(key), original)
            altered = copy.deepcopy(original)
            altered['steps'][0]['instruction'] = 'Must not overwrite saved instructions'
            self.assertEqual(store.begin(key, altered)[0], original)
            self.assertEqual(store.advance(identifier, 0), 1)
            with self.assertRaises(StorageUnavailable): store.advance(identifier, 0)
            store.pause(identifier)
            # Ensure this partial attempt is the one selected for resume.
            conn.execute('DELETE FROM drawings.attempts WHERE object_key=%s AND id<>%s', (key, identifier))
            self.assertEqual(store.begin(key, resume=True)[1:], (identifier, 1))
            self.assertEqual(store.advance(identifier, 1), 2)
            self.assertEqual(store.advance(identifier, 2), 3)
            self.assertEqual(conn.execute('SELECT status FROM drawings.attempts WHERE id=%s', (identifier,)).fetchone()[0], 'completed')
            self.assertNotEqual(store.begin(key, resume=True)[1], identifier)
            # A concurrent/cached plan cannot bypass exact-plan review approval.
            with self.assertRaises(StorageUnavailable):
                store.begin(key, reviewer='test-vision-v1')
            store.save_review(key, original, {'approved': True, 'reviewer': 'test-vision-v1'})
            self.assertTrue(store.reviewed(key, original, 'test-vision-v1'))
            self.assertFalse(store.reviewed(key, altered, 'test-vision-v1'))
            self.assertEqual(store.begin(key, reviewer='test-vision-v1')[0], original)
            store.invalidate(key, original)
            self.assertIsNone(store.lookup(key))
            self.assertEqual(conn.execute('SELECT plan_snapshot FROM drawings.attempts WHERE id=%s',
                                         (identifier,)).fetchone()[0], original)
            with self.assertRaises(StorageUnavailable):
                store.begin(key, altered, reviewer='test-vision-v1')
            self.assertIsNone(store.lookup(key))  # Rejected replacement rolled back.
            # Exercise a real empty butterfly cache inside this rollback-only test.
            conn.execute("DELETE FROM drawings.attempts WHERE object_key='butterfly'")
            conn.execute("DELETE FROM drawings.lessons WHERE object_key='butterfly'")
            guide = DrawingGuide(store)
            result = guide.handle({'action': 'lookup', 'object': 'butterfly'}, Mock(), 1)
            self.assertEqual(result['status'], 'needs_plan')
            self.assertIsNone(store.lookup('butterfly'))
        finally:
            conn.rollback()
            conn.close()
