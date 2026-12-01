import base64
import copy
import threading
import unittest
from unittest.mock import Mock

from PIL import Image, ImageDraw
from tutor.image_lessons import (ImageLessonPipeline, LessonUnavailable, LessonCancelled,
                                 png, split_sheet, validate_lesson, lesson_digest)
from tutor.image_guide import ImageDrawingGuide
from tutor.app import Timeline


def lesson():
    data = base64.b64encode(png(Image.new('RGB', (640,480), '#241F19'))).decode()
    item = {'version': 'test', 'steps': [{'instruction': f'Draw stroke {i+1}.', 'image': data} for i in range(6)],
            'review': {'approved': True}}
    item['review']['digest'] = lesson_digest(item)
    return item


class Store:
    def __init__(self):
        self.lessons, self.attempts = {}, {}
    def lookup_image(self, key, version): return self.lessons.get(key)
    def check_daily_limit(self, key, version, resume=False): pass
    def begin_image(self, key, version, prepared, resume=False, new_variant=False):
        if new_variant: self.lessons[key] = prepared
        else: self.lessons.setdefault(key, prepared)
        if resume and key in self.attempts and self.attempts[key] < 6:
            return self.lessons[key], key, self.attempts[key]
        self.attempts[key] = 0
        return self.lessons[key], key, 0
    def advance_image(self, key, expected):
        assert self.attempts[key] == expected
        self.attempts[key] += 1
        return self.attempts[key]
    def pause_image(self, key): pass


class ImageGuideTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.pipeline = Mock(version='test', budget=240)
        self.pipeline.prepare.return_value = lesson()
        self.guide = ImageDrawingGuide(self.store, self.pipeline)
        self.emit = Mock()
    def call(self, **args): return self.guide.handle(args, self.emit, 1)

    def test_lookup_prepares_once_then_reuses_and_each_step_requires_confirmation(self):
        first = self.call(action='lookup', object='bunny')
        self.assertEqual(first['step'], 1)
        self.assertFalse(first['reused'])
        self.assertIn('error', self.call(action='confirm', confirmed=True, step_token=first['step_token']))
        self.guide.note_input('Not yet')
        self.call(action='confirm', confirmed=True, step_token=self.guide.step_token)
        self.assertEqual(self.guide.completed, 0)
        for index in range(6):
            self.guide.note_input("I'm done")
            result = self.call(action='confirm', confirmed=True, step_token=self.guide.step_token)
            self.assertEqual(self.guide.completed, index+1)
        self.assertEqual(result['status'], 'completed')
        self.assertFalse(self.guide.active)
        self.assertTrue(self.call(action='lookup', object='bunny')['reused'])
        self.pipeline.prepare.assert_called_once()

    def test_new_way_bypasses_cache_and_passes_changes_and_previous_image(self):
        self.call(action='lookup', object='butterfly')
        previous = self.guide.plan
        self.pipeline.prepare.reset_mock()
        result = self.call(action='lookup', new_variant=True, preferences='easier with circles')
        self.assertFalse(result['reused'])
        self.assertTrue(self.pipeline.prepare.call_args.kwargs['fresh'])
        self.assertEqual(self.pipeline.prepare.call_args.kwargs['preferences'], 'easier with circles')
        self.assertEqual(self.pipeline.prepare.call_args.kwargs['previous'], previous)
        self.assertIn('error', self.call(action='lookup', object='butterfly', new_variant=True, resume=True))

    def test_failed_review_cannot_save_or_display(self):
        self.pipeline.prepare.side_effect = LessonUnavailable('Review rejected')
        result = self.call(action='lookup', object='butterfly')
        self.assertEqual(result['status'], 'unavailable')
        self.assertFalse(self.store.lessons)
        self.assertFalse(any(call.args[0] == 'drawing_image' for call in self.emit.call_args_list))
        self.assertFalse(self.guide.reviewing)

    def test_cancellation_during_generation_cannot_publish_late_result(self):
        started, finish = threading.Event(), threading.Event()
        def slow(*args, **kwargs):
            started.set()
            finish.wait(2)
            return lesson()
        self.pipeline.prepare.side_effect = slow
        result = []
        worker = threading.Thread(target=lambda: result.append(self.call(action='lookup', object='bunny')))
        worker.start()
        self.assertTrue(started.wait(1))
        self.guide.cancel_review()
        finish.set()
        worker.join(2)
        self.assertEqual(result[0]['status'], 'cancelled')
        self.assertFalse(self.store.lessons)

    def test_resume_and_repeat_do_not_advance(self):
        self.call(action='lookup', object='bunny')
        self.guide.note_input('done')
        self.call(action='confirm', confirmed=True, step_token=self.guide.step_token)
        self.guide.pause()
        result = self.call(action='lookup', object='bunny', resume=True)
        self.assertEqual(result['step'], 2)
        self.assertEqual(self.call(action='repeat')['step'], 2)


class ImagePipelineTests(unittest.TestCase):
    def test_first_rejection_researches_once_then_reviews_replacement(self):
        pipeline = ImageLessonPipeline(Mock(), Mock())
        pipeline.version = 'test'
        frames = [base64.b64decode(item['image']) for item in lesson()['steps']]
        pipeline.generate = Mock(return_value=(frames, b'sheet'))
        pipeline.research = Mock(return_value={'method': 'six steps', 'sources': []})
        pipeline.review = Mock(side_effect=[{'approved': False, 'feedback': ['wrong proportions']},
            {'approved': True, 'instructions': ['Draw one curve.']*6}])
        result = pipeline.prepare('object')
        self.assertTrue(result['review']['approved'])
        pipeline.research.assert_called_once()
        self.assertEqual(pipeline.review.call_count, 2)
        self.assertEqual(pipeline.generate.call_args.args[1]['method'], 'six steps')
        validate_lesson(result, 'test')

    def test_two_rejections_stop_and_cancelled_request_never_calls_generator(self):
        pipeline = ImageLessonPipeline(Mock(), Mock())
        pipeline.generate = Mock(return_value=([], b'sheet'))
        pipeline.research = Mock(return_value={'method': 'six steps', 'sources': []})
        pipeline.review = Mock(return_value={'approved': False, 'feedback': ['wrong object']})
        with self.assertRaises(LessonUnavailable): pipeline.prepare('object')
        self.assertEqual(pipeline.generate.call_count, 2)
        pipeline.generate.reset_mock()
        with self.assertRaises(LessonCancelled): pipeline.prepare('object', cancelled=lambda: True)
        pipeline.generate.assert_not_called()

    def test_cached_pixels_and_instructions_must_match_approval(self):
        valid = lesson()
        validate_lesson(valid, 'test')
        for field in ('instruction', 'image'):
            changed = copy.deepcopy(valid)
            changed['steps'][0][field] = 'tampered'
            with self.assertRaises(LessonUnavailable): validate_lesson(changed, 'test')
        with self.assertRaises(LessonUnavailable): validate_lesson(valid, 'new-version')

    def test_split_renders_six_steps_and_rejects_wrong_layout(self):
        from tutor.image_lessons import STEP_COLORS
        sheet = Image.new('RGB', (900,900), 'white')
        draw = ImageDraw.Draw(sheet)
        for index in range(6):
            x, y = (index%3)*300, (index//3)*300
            draw.ellipse((x+90,y+90,x+210,y+210), outline=STEP_COLORS[index], width=5)
        frames, contact = split_sheet(png(sheet))
        self.assertEqual(len(frames), 6)
        for frame in frames:
            import io
            with Image.open(io.BytesIO(frame)) as image:
                self.assertEqual(image.size, (640,480))
        with self.assertRaises(LessonUnavailable): split_sheet(png(Image.new('RGB', (1024,1024))))

    def test_pinned_image_survives_speech_and_interrupt_then_clears(self):
        timeline = Timeline()
        data = base64.b64decode(lesson()['steps'][0]['image'])
        timeline.event('drawing_image', data, 1, 0)
        original = timeline.drawing_image
        timeline.event('audio_start', {'time': 1}, 2, 1)
        timeline.event('interrupt', None, 3, 2)
        self.assertIs(timeline.drawing_image, original)
        timeline.event('clear_visual', None, 3, 3)
        self.assertIsNone(timeline.drawing_image)

class PipelineDiagnosticTests(unittest.TestCase):
    def test_provider_failure_has_terminal_event_and_safe_numeric_code(self):
        import sys
        import time
        from types import SimpleNamespace as Obj
        from unittest.mock import patch
        # No SDK/network dependency: exercise provider exception handling.
        types = Mock()
        error = RuntimeError('SECRET provider payload')
        error.code = 429
        client = Mock()
        client.models.generate_content.side_effect = error
        pipeline = ImageLessonPipeline(client, Mock())
        with patch.dict(sys.modules, {'google.genai': Obj(types=types)}), \
             patch('tutor.image_lessons.operation_event') as record:
            with self.assertRaises(LessonUnavailable):
                pipeline.call('lesson_review', 'private prompt', time.monotonic()+30,
                              lambda: False, json_output=True)
        self.assertEqual(record.call_args_list[0].args[0], 'operation_started')
        terminal = record.call_args_list[-1]
        self.assertEqual(sum(c.args[0] == 'operation_started' for c in record.call_args_list), 1)
        self.assertEqual(sum(c.args[0] == 'operation_failed' for c in record.call_args_list), 1)
        self.assertEqual(terminal.args[0], 'operation_failed')
        self.assertEqual(terminal.kwargs['code'], 429)
        self.assertEqual(terminal.kwargs['operation_id'], record.call_args_list[0].kwargs['operation_id'])
        self.assertNotIn('SECRET', str(record.call_args_list))
        self.assertNotIn('private prompt', str(record.call_args_list))
