"""Confirmation-gated drawing lessons. Model plans are bounded static data only."""
import copy
import json
import re
import time
import threading
import unicodedata
from uuid import uuid4

from .drawing_store import DrawingStore, StorageUnavailable
from .protocol import InvalidPayload, Scene, bounded_text, parse_scene, tool_declaration
from .live_controls import words
from .drawing_review import review_geometry
from .drawing_vision import configured_reviewer, ReviewUnavailable

STATIC = {'draw_curve', 'draw_circle', 'draw_rectangle', 'draw_line', 'draw_path'}


def object_key(value):
    if not isinstance(value, str):
        raise InvalidPayload('Give a short object name')
    key = ' '.join(unicodedata.normalize('NFKC', value).casefold().split())
    key = re.sub(r'^(a|an|the) ', '', key)
    if not key or len(key) > 80 or any(unicodedata.category(c)[0] not in 'LMN' and c not in ' -' for c in key):
        raise InvalidPayload('Give a short object name without punctuation')
    return key


def validate_plan(plan):
    """Reject the entire lesson if any step is invalid; never skip a child's step."""
    try:
        if len(json.dumps(plan, allow_nan=False)) > 32768:
            raise InvalidPayload('Lesson is too large')
        if not isinstance(plan, dict) or set(plan) != {'steps'}:
            raise InvalidPayload('A lesson needs steps')
        steps = plan['steps']
        if not isinstance(steps, list) or not 2 <= len(steps) <= 12:
            raise InvalidPayload('Use 2–12 simple steps')
        result, cumulative = [], []
        for step in steps:
            if not isinstance(step, dict) or set(step) != {'instruction', 'additions'}:
                raise InvalidPayload('Each step needs instruction and additions')
            instruction = bounded_text(step['instruction'], 240).strip()
            additions = step['additions']
            if not instruction or not isinstance(additions, list) or not 1 <= len(additions) <= 2:
                raise InvalidPayload('Each step needs a short instruction and only 1–2 simple strokes')
            clean = []
            for raw in additions:
                if not isinstance(raw, dict) or raw.get('primitive') not in STATIC:
                    raise InvalidPayload('Drawing lessons use static outlines only')
                if raw.get('primitive') == 'draw_path' and len(raw.get('points', [])) > 7:
                    raise InvalidPayload('Split complex outlines into steps with at most 7 points per stroke')
                if raw.get('start_ms', 0) != 0 or raw.get('duration_ms', 0) != 0 or raw.get('fill', False):
                    raise InvalidPayload('Use unfilled static outlines, without timed reveals')
                clean.append(dict(raw, start_ms=0, duration_ms=0))
            scene = parse_scene({'render': cumulative + clean})
            if scene.rejected:
                raise InvalidPayload(scene.rejected[0])
            # Validate complete extents, not only center coordinates.
            for shape in clean:
                kind = shape['primitive']
                if kind == 'draw_circle':
                    x, y, r = shape['x'], shape['y'], shape['radius']
                    points = [(x-r, y-r), (x+r, y+r)]
                elif kind == 'draw_rectangle':
                    x, y = shape['x'], shape['y']
                    points = [(x, y), (x+shape['w'], y+shape['h'])]
                else:
                    points = shape['points']
                if any(not (70 <= x <= 570 and 70 <= y <= 410) for x, y in points):
                    raise InvalidPayload('Keep the whole outline inside x=70..570, y=70..410')
            cumulative += clean
            result.append({'instruction': instruction, 'additions': clean})
        return {'steps': result}
    except (TypeError, KeyError, OverflowError, RecursionError):
        raise InvalidPayload('Invalid drawing lesson') from None


def drawing_declaration():
    shape = copy.deepcopy(tool_declaration()['parameters_json_schema']['properties']['render']['items'])
    shape['properties'] = {key: value for key, value in shape['properties'].items()
        if key in {'primitive', 'id', 'color', 'width', 'points', 'closed', 'x', 'y', 'radius', 'w', 'h'}}
    shape['properties']['primitive']['enum'] = sorted(STATIC)
    shape['properties']['points']['maxItems'] = 7
    shape['required'] = ['primitive', 'id']
    return {'name': 'drawing_guide', 'behavior': 'NON_BLOCKING',
        'description': 'Teach drawing on paper one confirmed step at a time. ALWAYS lookup first using a canonical singular English object name (cats/kitty => cat). Cached lessons are reused. If lookup says needs_plan, generate a plan and preview it, review measured geometry, then create with review_token. Confirm only after the child explicitly completed the CURRENT step; use its exact step_token. Never confirm on silence, a question, or not yet. repeat helps without advancing; pause saves progress. resume=true on lookup resumes a saved unfinished attempt when asked.',
        'parameters_json_schema': {'type': 'object', 'additionalProperties': False, 'required': ['action'],
            'properties': {
                'action': {'type': 'string', 'enum': ['lookup', 'preview', 'create', 'confirm', 'repeat', 'pause']},
                'review_token': {'type': 'string'},
                'object': {'type': 'string', 'maxLength': 80},
                'resume': {'type': 'boolean'},
                'step_token': {'type': 'string'},
                'confirmed': {'type': 'boolean'},
                'plan': {'type': 'object', 'additionalProperties': False, 'required': ['steps'],
                    'properties': {'steps': {'type': 'array', 'minItems': 2, 'maxItems': 12,
                        'items': {'type': 'object', 'additionalProperties': False,
                            'required': ['instruction', 'additions'], 'properties': {
                                'instruction': {'type': 'string', 'maxLength': 240},
                                'additions': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'items': shape}}}}}}}}}


class DrawingGuide:
    def __init__(self, store=None, clock=time.monotonic, reviewer=None):
        self.store = store if store is not None else DrawingStore()
        self._state_lock = threading.RLock()
        self.reviewer = reviewer if reviewer is not None else configured_reviewer()
        self.review_epoch = 0
        self.reviewing = False
        self.review_deadline = 0
        self.clock = clock
        self.plan = None
        self.key = self.pending_key = None
        self.attempt = None
        self.completed = 0
        self.step_token = ''
        self.input_revision = self.shown_revision = 0
        self.input_text = ''
        self.requested = False
        self.candidate = None
        self.review_token = ''
        self.preview_count = 0
        self.last_activity = clock()

    @property
    def active(self):
        return self.attempt is not None and self.completed < len(self.plan['steps'])

    def note_input(self, text):
        self.input_revision += 1
        self.input_text = (self.input_text + text)[-1000:]
        if re.search(r'\b(draw|drawing|sketch)\b|வரைய|வரைதல்', words(self.input_text)):
            self.requested = True
        self.last_activity = self.clock()

    def permits_exit(self):
        return bool(re.search(r'\b(stop|pause|sleep|goodbye|bye|quit|cancel)\b|no pictures|just talk|voice only|something else|தூங்கு|போதும்|வேண்டாம்', words(self.input_text)))

    def quiet_expired(self):
        # Drawing on paper takes longer than a spoken turn; overall session cap remains.
        return self.clock() - self.last_activity >= 300

    def end_turn(self):
        # A response already handled as a question/help cannot later be reused as
        # confirmation by an unsolicited model continuation.
        self.shown_revision = self.input_revision
        self.input_text = ''

    def pause(self):
        with self._state_lock:
            self.cancel_review()
            if self.active:
                self.store.pause(self.attempt)
            self.attempt = None
            self.pending_key = None
            self.requested = False

    def cancel_review(self):
        with self._state_lock:
            self.review_epoch += 1
            self.reviewing = False
            self.candidate, self.review_token = None, ''

    def _review(self, key, plan, emit, turn):
        epoch = self.review_epoch
        remaining = self.review_deadline-self.clock()
        if remaining <= 0:
            raise ReviewUnavailable('Drawing review time budget exhausted; please try again')
        self.reviewing = True
        emit('review_started', None, turn)
        emit('progress', 'Checking drawing quality', turn)
        try:
            # State transitions are atomic, but the slow model call never holds
            # the lock: explicit pause/cancel must remain available during inference.
            self._state_lock.release()
            try:
                result = self.reviewer.review(key, plan, timeout=remaining,
                                              cancelled=lambda: epoch != self.review_epoch)
            finally:
                self._state_lock.acquire()
            if epoch != self.review_epoch:
                raise ReviewUnavailable('Drawing review cancelled')
            self.store.save_review(key, plan, result)
            return result
        finally:
            if epoch == self.review_epoch:
                self.reviewing = False

    def _begin(self, key, plan=None, resume=False):
        options = {'reviewer': self.reviewer.version} if self.reviewer else {}
        return self.store.begin(key, plan, resume=resume, **options)

    def _show(self, emit, turn, *, new_step=False):
        if new_step:
            self.step_token = uuid4().hex
            self.last_activity = self.clock()
        self.shown_revision = self.input_revision
        self.input_text = ''
        index = min(self.completed, len(self.plan['steps'])-1)
        commands = [command for step in self.plan['steps'][:index+1] for command in step['additions']]
        emit('drawing_scene', Scene(commands=copy.deepcopy(commands)), turn)
        emit('drawing_status', f'Drawing · step {index+1} of {len(self.plan["steps"])} · take your time', turn)
        return {'status': 'waiting_for_confirmation', 'object': self.key,
                'step': index+1, 'total_steps': len(self.plan['steps']),
                'step_token': self.step_token, 'instruction': self.plan['steps'][index]['instruction'],
                'ask': 'Tell me when you have finished this step.', 'progress_saved': True}

    def handle(self, args, emit, turn):
        with self._state_lock:
            return self._handle(args, emit, turn)

    def _handle(self, args, emit, turn):
        epoch = self.review_epoch
        try:
            if not isinstance(args, dict):
                raise InvalidPayload('Invalid drawing request')
            action = args.get('action')
            if self.reviewing and action != 'pause':
                return {'status': 'review_pending', 'instruction': 'Wait for the visual review result before another drawing action.'}
            if action == 'lookup':
                key = object_key(args.get('object'))
                cached = self.store.lookup(key)  # Mandatory read before ANY generation.
                if cached is not None:
                    validate_plan(cached)
                self.pause()
                epoch = self.review_epoch
                self.key, self.pending_key = key, key
                self.candidate, self.review_token, self.preview_count = None, '', 0
                self.requested = True
                self.review_deadline = self.clock()+getattr(self.reviewer, 'total_budget', 360)
                review = None
                if cached is not None and self.reviewer and not self.store.reviewed(key, cached, self.reviewer.version):
                    review = self._review(key, cached, emit, turn)
                    if not review['approved']:
                        self.store.invalidate(key, cached)
                        cached = None
                if cached is None:
                    emit('clear_visual', None, turn)
                    return {'status': 'needs_plan', 'object': key, 'previous_review': review,
                            'instruction': 'Create 2–12 very simple incremental steps. Each adds only 1–2 simple strokes: a curve, standing line, sleeping line or slanting line. Split complex outlines into several steps, at most 7 points per path. Do not start teaching until create succeeds.'}
                self.plan, self.attempt, self.completed = self._begin(key, resume=args.get('resume') is True)
                self.pending_key = None
                return dict(self._show(emit, turn, new_step=True), reused=True)
            if action == 'preview':
                if self.pending_key is None or object_key(args.get('object')) != self.pending_key:
                    raise InvalidPayload('Lookup an uncached object before previewing its plan')
                if self.preview_count >= 3:
                    raise InvalidPayload('Preview limit reached; ask to try again rather than keep the child waiting')
                self.preview_count += 1
                self.candidate, self.review_token = None, ''
                candidate = validate_plan(args.get('plan'))
                geometry = review_geometry(candidate)
                if self.reviewer:
                    review = self._review(self.pending_key, candidate, emit, turn)
                    if not review['approved']:
                        return {'status': 'revision_required', 'review': review, 'geometry': geometry,
                                'instruction': 'Correct the listed visual problems and preview a revised dynamic plan. Do not teach or create this plan. Maximum three previews within the remaining review time budget.'}
                    self.candidate, self.review_token = candidate, uuid4().hex
                    return {'status': 'approved', 'review_token': self.review_token, 'review': review,
                            'instruction': 'Visual checks passed. Call create with this exact review_token before teaching.'}
                self.candidate, self.review_token = candidate, uuid4().hex
                return {'status': 'review_required', 'review_token': self.review_token,
                        'geometry': geometry,
                        'instruction': 'Review actual stroke bounds, proportions and endpoint gaps against the requested object. Check intended attachments and relative sizes. Revise with preview if wrong; otherwise create with this review_token. This is geometry feedback, not proof the image is recognizable.'}
            if action == 'create':
                if self.pending_key is None or object_key(args.get('object')) != self.pending_key:
                    raise InvalidPayload('Lookup this object first; do not replace a cached lesson')
                if self.candidate is None or args.get('review_token') != self.review_token:
                    raise InvalidPayload('Preview and review the dynamic plan first, then create with its review_token')
                plan = self.candidate
                if 'plan' in args and validate_plan(args['plan']) != plan:
                    raise InvalidPayload('The plan changed; preview the revised plan before saving')
                self.plan, self.attempt, self.completed = self._begin(self.pending_key, plan)
                self.pending_key = None
                self.candidate, self.review_token = None, ''
                return self._show(emit, turn, new_step=True)
            if action == 'pause':
                if (self.active or self.reviewing) and not self.permits_exit():
                    return {'error': 'The current step is still waiting. I am done means confirm this step, not pause the lesson. Use confirm with its step_token.', 'advanced': False}
                self.pause()
                emit('clear_visual', None, turn)
                return {'status': 'paused', 'progress_saved': True}
            if not self.active:
                raise InvalidPayload('No unfinished drawing lesson; lookup an object to begin')
            if action == 'repeat' or (action == 'confirm' and args.get('confirmed') is not True):
                return self._show(emit, turn)
            if action == 'confirm':
                if args.get('step_token') != self.step_token or self.input_revision <= self.shown_revision:
                    raise InvalidPayload('Wait for a fresh child confirmation of this exact step')
                # Extra guard for common negative/help responses. Gemini handles meaning
                # in the child's language; this is not a speech-recognition replacement.
                if re.search(r'\b(no|not|wait|help|cannot|can t)\b|இல்லை|இன்னும்|முடியல', words(self.input_text)):
                    return self._show(emit, turn)
                self.completed = self.store.advance(self.attempt, self.completed)
                if self.active:
                    return self._show(emit, turn, new_step=True)
                self.shown_revision = self.input_revision
                self.input_text = ''
                emit('drawing_status', 'Drawing complete · your work is saved', turn)
                return {'status': 'completed', 'object': self.key, 'completed_steps': self.completed,
                    'progress_saved': True,
                    'say': 'Describe the shapes and effort the child used, without scores or praise labels. Then gently invite drawing the whole object again from the beginning on a fresh part of the paper. Do not restart unless asked.'}
            raise InvalidPayload('Unknown drawing action')
        except (InvalidPayload, ValueError) as error:
            return {'error': str(error), 'advanced': False}
        except StorageUnavailable:
            return {'error': 'Drawing storage is unavailable. Explain gently and ask to try again; do not claim a step was saved or advance it.', 'advanced': False}
        except ReviewUnavailable as error:
            if epoch == self.review_epoch:
                self.candidate, self.review_token = None, ''
            return {'status': 'review_unavailable', 'error': str(error), 'advanced': False,
                    'instruction': 'Explain gently that the drawing could not be checked. Offer to try later or continue talking. Do not create or show an unchecked lesson.'}
