import asyncio
import copy
import io
import json
import threading
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

from test_drawing_guide import MemoryStore, PLAN
from tutor.drawing_guide import DrawingGuide, validate_plan
from tutor.drawing_vision import (VisionReviewer, ReviewUnavailable, BLIND_SCHEMA, CHECKS,
                                 plan_hash, render_images)
from tutor.live import receive_turns
from tutor.app import Timeline


class ReviewedStore(MemoryStore):
    def __init__(self):
        super().__init__()
        self.reviews = {}
        self.invalidated = []

    def reviewed(self, key, plan, reviewer):
        return self.reviews.get((key, plan_hash(plan), reviewer), {}).get('approved') is True

    def save_review(self, key, plan, result):
        self.reviews[key, plan_hash(plan), result['reviewer']] = result

    def invalidate(self, key, plan):
        self.invalidated.append(copy.deepcopy(plan))
        del self.plans[key]

    def begin(self, key, plan=None, resume=False, reviewer=None):
        if reviewer:
            assert self.reviewed(key, plan or self.plans[key], reviewer)
        return super().begin(key, plan, resume)


def reviewer(approved=True):
    return Obj(version='test-v1', review=Mock(return_value={
        'approved': approved, 'reviewer': 'test-v1', 'checks': {'feedback': [] if approved else ['Wrong proportions']}}))


class VisionGuideTests(unittest.TestCase):
    def setUp(self):
        self.store, self.reviewer, self.emit = ReviewedStore(), reviewer(), Mock()
        self.guide = DrawingGuide(self.store, reviewer=self.reviewer)

    def call(self, **args):
        return self.guide.handle(args, self.emit, 1)

    def test_only_reviewed_exact_plan_can_be_saved_and_cached_review_is_reused(self):
        self.call(action='lookup', object='face')
        result = self.call(action='preview', object='face', plan=PLAN)
        self.assertEqual(result['status'], 'approved')
        self.assertFalse(self.store.plans)
        self.call(action='create', object='face', review_token=result['review_token'])
        self.assertTrue(self.guide.active)
        result = self.call(action='lookup', object='face')
        self.assertTrue(result['reused'])
        self.reviewer.review.assert_called_once()
        self.reviewer.version = 'test-v2'
        self.reviewer.review.return_value['reviewer'] = 'test-v2'
        self.call(action='lookup', object='face')
        self.assertEqual(self.reviewer.review.call_count, 2)

    def test_rejected_cached_plan_cannot_be_taught_and_feedback_allows_dynamic_replacement(self):
        self.store.plans['face'] = validate_plan(PLAN)
        self.reviewer.review.return_value['approved'] = False
        result = self.call(action='lookup', object='face')
        self.assertEqual(result['status'], 'needs_plan')
        self.assertTrue(self.store.invalidated)
        self.assertFalse(self.guide.active)
        self.assertFalse(any(c.args[0] == 'drawing_scene' for c in self.emit.call_args_list))

    def test_rejected_timeout_and_malformed_review_never_issue_create_token(self):
        self.call(action='lookup', object='face')
        self.reviewer.review.return_value['approved'] = False
        result = self.call(action='preview', object='face', plan=PLAN)
        self.assertEqual(result['status'], 'revision_required')
        self.assertNotIn('review_token', result)
        self.reviewer.review.side_effect = ReviewUnavailable('Timed out')
        result = self.call(action='preview', object='face', plan=PLAN)
        self.assertEqual(result['status'], 'review_unavailable')
        self.assertIn('error', self.call(action='create', object='face', review_token=''))
        self.assertFalse(self.store.plans)

    def test_pause_during_review_cannot_publish_late_approval(self):
        self.call(action='lookup', object='face')
        def cancel(*args, **kwargs):
            self.guide.pause()
            return {'approved': True, 'reviewer': 'test-v1'}
        self.reviewer.review.side_effect = cancel
        result = self.call(action='preview', object='face', plan=PLAN)
        self.assertEqual(result['status'], 'review_unavailable')
        self.assertFalse(self.store.reviews)
        self.assertFalse(self.guide.review_token)

    def test_total_budget_exhaustion_does_not_call_model(self):
        self.call(action='lookup', object='face')
        self.guide.review_deadline = 0
        self.assertEqual(self.call(action='preview', object='face', plan=PLAN)['status'], 'review_unavailable')
        self.reviewer.review.assert_not_called()


class ReviewerTests(unittest.TestCase):
    def test_review_status_survives_acknowledgment_audio(self):
        timeline = Timeline()
        timeline.event('review_started', None, 1, 10)
        timeline.event('audio_start', {'time': 11}, 1, 11)
        timeline.event('audio_idle', None, 1, 12)
        self.assertEqual(timeline.activity(20), ('Checking drawing quality', True, 10))
        timeline.event('review_finished', None, 1, 21)
        self.assertNotEqual(timeline.activity(22)[0], 'Checking drawing quality')

    def test_model_digest_change_cannot_reuse_approval(self):
        model = VisionReviewer(expected_digest='pinned')
        payload = json.dumps({'models':[{'name':'qwen3.5:4b','digest':'changed'}]}).encode()
        with patch('urllib.request.urlopen', return_value=io.BytesIO(payload)):
            with self.assertRaises(ReviewUnavailable):
                model._verify_model()

    def test_blind_stage_has_no_label_or_instructions_and_second_stage_uses_pixels(self):
        model = VisionReviewer()
        responses = [{'object': 'face', 'confidence': 'high', 'visible_parts': 'eyes and smile'},
                     {**dict.fromkeys(CHECKS, True), 'feedback': []}]
        with patch.object(model, '_chat', side_effect=responses) as chat:
            result = model.review('secret intended subject', validate_plan(PLAN))
        self.assertTrue(result['approved'])
        first, second = chat.call_args_list
        self.assertNotIn('secret intended subject', first.args[0])
        self.assertNotIn(PLAN['steps'][0]['instruction'], first.args[0])
        self.assertEqual(len(first.args[1]), 1)
        self.assertEqual(len(second.args[1]), 1)
        self.assertTrue(all(data.startswith(b'\x89PNG') for data in second.args[1]))
        self.assertIn('secret intended subject', second.args[0])

    def test_low_confidence_or_any_failed_check_rejects(self):
        for confidence, check in [('low', True), ('high', False)]:
            model = VisionReviewer()
            with patch.object(model, '_chat', side_effect=[
                {'object':'unknown','confidence':confidence,'visible_parts':'lines'},
                {**dict.fromkeys(CHECKS, True), 'curves': check, 'feedback': []}]):
                self.assertFalse(model.review('face', validate_plan(PLAN))['approved'])

    def test_truncated_invalid_or_offline_response_fails_closed(self):
        model = VisionReviewer()
        for payload in [b'not json', json.dumps({'done': True, 'done_reason': 'length'}).encode(),
                        json.dumps({'done': True, 'done_reason': 'stop', 'message': {'content':'{}'}}).encode()]:
            with patch('urllib.request.urlopen', return_value=io.BytesIO(payload)):
                with self.assertRaises(ReviewUnavailable):
                    model._chat('test', [], BLIND_SCHEMA, float('inf'))
        with patch('urllib.request.urlopen', side_effect=OSError()):
            with self.assertRaises(ReviewUnavailable):
                model._chat('test', [], BLIND_SCHEMA, float('inf'))


class AsyncReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_audio_and_cancellation_work_while_model_is_busy(self):
        store, model, emit = ReviewedStore(), reviewer(), Mock()
        guide = DrawingGuide(store, reviewer=model)
        guide.handle({'action':'lookup','object':'face'}, emit, 1)
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        def review(*args, **kwargs):
            loop.call_soon_threadsafe(entered.set)
            release.wait(2)
            return {'approved': True, 'reviewer':'test-v1'}
        model.review.side_effect = review
        class Finished(Exception): pass
        async def receive():
            yield Obj(tool_call=Obj(function_calls=[Obj(name='drawing_guide',id='review1',
                args={'action':'preview','object':'face','plan':PLAN})]))
            await asyncio.wait_for(entered.wait(), 1)
            yield Obj(data=b'\0\0')
            yield Obj(tool_call_cancellation=Obj(ids=['review1']))
            release.set()
            await asyncio.sleep(.03)
            raise Finished()
        session = Obj(receive=receive, send_tool_response=AsyncMock())
        audio = Obj(enqueue=AsyncMock(), interrupt=AsyncMock())
        try:
            with self.assertRaises(Finished):
                await receive_turns(session, audio, emit, Obj(FunctionResponse=lambda **kw: kw), drawing=guide)
        finally:
            release.set()
        audio.enqueue.assert_awaited_once()
        session.send_tool_response.assert_not_awaited()
        self.assertFalse(store.reviews)
        self.assertFalse(guide.review_token)


class CloudReviewerTests(unittest.TestCase):
    def test_cloud_requires_explicit_client_and_no_local_fallback(self):
        from tutor.drawing_vision import GeminiReviewer
        with self.assertRaises(ReviewUnavailable):
            GeminiReviewer()._chat('test', [], BLIND_SCHEMA, float('inf'))

    def test_cloud_sends_images_schema_and_bounded_request(self):
        import time
        from google.genai import types
        from tutor.drawing_vision import GeminiReviewer
        client = Mock()
        client.models.generate_content.return_value = Obj(
            candidates=[Obj(finish_reason=types.FinishReason.STOP)],
            text=json.dumps({'object':'face', 'confidence':'high', 'visible_parts':'eyes'}),
            usage_metadata=None, model_version='gemini-3.8-flash-test')
        model = GeminiReviewer(client)
        result = model._chat('test', [b'png'], BLIND_SCHEMA, time.monotonic()+5)
        self.assertEqual(result['object'], 'face')
        call = client.models.generate_content.call_args.kwargs
        self.assertEqual(call['model'], 'gemini-3.8-flash')
        self.assertEqual(call['contents'].parts[1].inline_data.data, b'png')
        self.assertEqual(call['config'].http_options.retry_options.attempts, 1)
        self.assertLessEqual(call['config'].http_options.timeout, 5000)
        self.assertEqual(call['config'].response_json_schema, BLIND_SCHEMA)
        for text, finish in [('{}', types.FinishReason.STOP), ('{}', types.FinishReason.MAX_TOKENS),
                             ('not json', types.FinishReason.STOP)]:
            client.models.generate_content.return_value.text = text
            client.models.generate_content.return_value.candidates[0].finish_reason = finish
            with self.assertRaises(ReviewUnavailable):
                model._chat('test', [], BLIND_SCHEMA, time.monotonic()+1)
        client.models.generate_content.side_effect = RuntimeError('private request data')
        with self.assertRaises(ReviewUnavailable) as caught:
            model._chat('test', [], BLIND_SCHEMA, time.monotonic()+1)
        self.assertNotIn('private', str(caught.exception))

    def test_configured_cloud_provider_uses_client(self):
        from tutor.drawing_vision import configured_reviewer, GeminiReviewer
        with patch.dict('os.environ', {'TUTOR_DRAWING_VISION':'1', 'TUTOR_DRAWING_VISION_PROVIDER':'gemini',
                                      'TUTOR_DRAWING_VISION_MODEL':'gemini-3.8-flash'}):
            client = Mock()
            model = configured_reviewer(client)
            self.assertIsInstance(model, GeminiReviewer)
            self.assertIs(model.client, client)
