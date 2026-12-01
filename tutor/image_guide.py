"""One backend prepare operation; Live only starts, speaks and confirms steps."""
import base64
import re
import threading
import time
import unicodedata
from uuid import uuid4

from .image_lessons import LessonUnavailable, LessonCancelled
from .image_store import ImageLessonStore, DailyDrawingLimit
from .drawing_store import StorageUnavailable
from .live_controls import words
from .monitor import operation, operation_event


def object_key(value):
    if not isinstance(value, str):
        raise ValueError('Give a short object name')
    key = ' '.join(unicodedata.normalize('NFKC', value).casefold().split())
    key = re.sub(r'^(a|an|the) ', '', key)
    if not key or len(key) > 80 or any(unicodedata.category(c)[0] not in 'LMN' and c not in ' -' for c in key):
        raise ValueError('Give a short object name without punctuation')
    return key


def image_drawing_declaration():
    return {'name': 'drawing_guide', 'behavior': 'NON_BLOCKING',
        'description': 'Teach drawing on paper. lookup prepares a complete reviewed image lesson in the backend. '
            'Do not generate plans or call preview/create. Wait for the result. confirm advances only after '
            'fresh completion of the CURRENT step; repeat helps without advancing; pause only when asked. '
            'For another way, different steps, easier or changed style, call lookup with new_variant=true '
            'and preferences describing the requested change. Never say only one drawing is available.',
        'parameters_json_schema': {'type': 'object', 'required': ['action'], 'additionalProperties': False,
            'properties': {'action': {'type': 'string', 'enum': ['lookup', 'confirm', 'repeat', 'pause']},
                'object': {'type': 'string', 'maxLength': 80}, 'resume': {'type': 'boolean'},
                'new_variant': {'type': 'boolean'},
                'preferences': {'type': 'string', 'maxLength': 400},
                'confirmed': {'type': 'boolean'}, 'step_token': {'type': 'string'}}}}


class ImageDrawingGuide:
    prepares_lessons = True
    def __init__(self, store=None, pipeline=None, clock=time.monotonic):
        self.store = store if store is not None else ImageLessonStore()
        self.pipeline, self.clock = pipeline, clock
        self.lock = threading.RLock()
        self.plan, self.attempt, self.key = None, None, None
        self.completed, self.epoch = 0, 0
        self.reviewing, self.review_deadline, self.requested = False, 0, False
        self.input_revision = self.shown_revision = 0
        self.input_text, self.step_token = '', ''
        self.last_activity = clock()

    @property
    def active(self):
        return self.attempt is not None and self.plan is not None and self.completed < 6

    def note_input(self, text):
        with self.lock:
            self.input_revision += 1
            self.input_text = (self.input_text + text)[-1000:]
            if re.search(r'\b(draw|drawing|sketch)\b|வரைய|வரைதல்', words(self.input_text)):
                self.requested = True
            self.last_activity = self.clock()

    def end_turn(self):
        with self.lock:
            self.shown_revision = self.input_revision
            self.input_text = ''

    def permits_exit(self):
        return bool(re.search(r'\b(stop|pause|sleep|goodbye|bye|quit|cancel)\b|no pictures|just talk|voice only|something else|தூங்கு|போதும்|வேண்டாம்', words(self.input_text)))

    def quiet_expired(self):
        return self.clock()-self.last_activity >= 300

    def cancel_review(self):
        with self.lock:
            self.epoch += 1
            self.reviewing = False

    def pause(self):
        with self.lock:
            self.cancel_review()
            if self.active:
                self.store.pause_image(self.attempt)
            self.attempt, self.requested = None, False

    def show(self, emit, turn, new=False):
        if new:
            self.step_token = uuid4().hex
        self.shown_revision = self.input_revision
        self.input_text = ''
        self.last_activity = self.clock()
        step = self.plan['steps'][min(self.completed, 5)]
        emit('drawing_image', base64.b64decode(step['image']), turn)
        emit('drawing_status', f'Drawing · step {min(self.completed+1,6)} of 6 · take your time', turn)
        return {'status': 'waiting_for_confirmation', 'object': self.key, 'step': self.completed+1,
                'total_steps': 6, 'step_token': self.step_token, 'instruction': step['instruction'],
                'ask': 'Invite completion naturally; answer questions and rephrase help without advancing.',
                'can_generate_another_way': True, 'progress_saved': True}

    def prepare(self, args, emit, turn):
        key = object_key(args.get('object') or self.key)
        preferences = args.get('preferences', '')
        if not isinstance(preferences, str) or len(preferences) > 400:
            raise ValueError('Use a short description of the requested change')
        fresh = args.get('new_variant') is True or bool(preferences.strip())
        if fresh and args.get('resume') is True:
            raise ValueError('Choose a new version or resume the existing one')
        with self.lock:
            if self.reviewing:
                return {'status': 'review_pending', 'instruction': 'Wait for the preparation result.'}
            if self.pipeline is None:
                raise LessonUnavailable('Drawing generation is not configured')
            self.store.check_daily_limit(key, self.pipeline.version, resume=args.get('resume') is True)
            previous = self.plan if self.key == key else None
            self.pause()
            epoch = self.epoch
            self.key, self.requested, self.reviewing = key, True, True
            self.review_deadline = self.clock()+self.pipeline.budget
        cancelled = lambda: self.epoch != epoch
        def progress(text):
            if not cancelled(): emit('drawing_progress', text, turn)
        emit('clear_visual', None, turn)
        emit('review_started', None, turn)
        try:
            progress('Preparing your drawing')
            with operation('drawing_cache_lookup'):
                cached = self.store.lookup_image(key, self.pipeline.version)
            previous = previous or cached
            if fresh and previous is None and hasattr(self.store, 'previous_image'):
                previous = self.store.previous_image(key)
            lesson = None if fresh else cached
            reused = lesson is not None
            operation_event('drawing_cache', status='hit' if reused else 'miss')
            if lesson is None:
                lesson = self.pipeline.prepare(key, progress, cancelled,
                    preferences=preferences, previous=previous if fresh else None, fresh=fresh)
            with self.lock:
                if cancelled(): raise LessonCancelled('Drawing cancelled')
                self.plan, self.attempt, self.completed = self.store.begin_image(
                    key, self.pipeline.version, lesson, resume=args.get('resume') is True, new_variant=fresh)
                return dict(self.show(emit, turn, new=True), reused=reused)
        finally:
            with self.lock:
                if not cancelled(): self.reviewing = False

    def handle(self, args, emit, turn):
        try:
            if not isinstance(args, dict): raise ValueError('Invalid drawing request')
            action = args.get('action')
            if action == 'lookup': return self.prepare(args, emit, turn)
            with self.lock:
                if action == 'pause':
                    if (self.active or self.reviewing) and not self.permits_exit():
                        return {'error': 'Done confirms the current step; pause only when asked to stop.', 'advanced': False}
                    self.pause()
                    emit('clear_visual', None, turn)
                    return {'status': 'paused', 'progress_saved': True}
                if not self.active: raise ValueError('Start a lesson with lookup first')
                if action == 'repeat' or (action == 'confirm' and args.get('confirmed') is not True):
                    return self.show(emit, turn)
                if action == 'confirm':
                    if args.get('step_token') != self.step_token or self.input_revision <= self.shown_revision:
                        raise ValueError('Wait for fresh confirmation of this exact step')
                    if re.search(r'\b(no|not|wait|help|cannot|can t)\b|இல்லை|இன்னும்|முடியல', words(self.input_text)):
                        return self.show(emit, turn)
                    self.completed = self.store.advance_image(self.attempt, self.completed)
                    if self.active: return self.show(emit, turn, new=True)
                    self.shown_revision, self.input_text = self.input_revision, ''
                    emit('drawing_status', 'Drawing complete · your work is saved', turn)
                    return {'status': 'completed', 'object': self.key, 'completed_steps': 6,
                            'progress_saved': True, 'say': 'Describe the shapes and effort, then invite drawing it again on paper. Do not claim to see the child’s paper.'}
                raise ValueError('Use lookup, confirm, repeat or pause; generation is handled by the backend')
        except DailyDrawingLimit:
            self.requested = True
            if not self.active:
                # Keep the existing Live guard against fallback drawing tools active.
                self.attempt = None
            operation_event('drawing_daily_limit', status='daily_limit_reached')
            return {'status': 'daily_limit_reached', 'daily_limit': 2,
                    'instruction': 'Explain warmly that we have started our two drawing lessons for today. '
                        'We can continue an unfinished lesson, or draw something new tomorrow. '
                        'Do not generate another drawing, use another visual tool to bypass the limit, '
                        'or automatically switch activities. Let the child choose what to do next.'}
        except LessonCancelled:
            return {'status': 'cancelled', 'instruction': 'The drawing request was cancelled.'}
        except (LessonUnavailable, StorageUnavailable) as error:
            operation_event('drawing_unavailable', error_type=type(error).__name__)
            print(f'Drawing lesson unavailable: {type(error).__name__}: {error}', flush=True)
            return {'status': 'unavailable', 'error': str(error),
                    'instruction': 'Say this drawing is not ready yet and ask whether to try again later. Do not automatically switch to a story or invent a drawing.'}
        except (ValueError, TypeError) as error:
            return {'error': str(error), 'advanced': False}
