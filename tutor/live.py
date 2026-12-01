"""Optional Gemini Live adapter; no SDK import or network activity until the gate passes."""
import asyncio
import time
from contextlib import AsyncExitStack
from pathlib import Path

from .audio import PulseAudio
from .protocol import parse_scene, tool_declaration
from .safety import read_api_key
from .idle import IdleTimer, ReplyTimer
from .live_controls import LiveControls, control_declaration
from .protocol import Scene
from .visuals import local_visual, visual_declaration
from .image_guide import ImageDrawingGuide as DrawingGuide, image_drawing_declaration as drawing_declaration
from .image_lessons import ImageLessonPipeline
from .monitor import SessionTrace, current_trace, operation_event
from .drawing_store import StorageUnavailable


class LiveTransportTimeout(RuntimeError):
    """An inner transport/task timeout, distinct from the total session limit."""


def live_config():
    canvas = tool_declaration()
    canvas["behavior"] = "NON_BLOCKING"  # Drawing must not hold up speech.
    return {"response_modalities": ["AUDIO"],
            "system_instruction": Path(__file__).with_name("system_instruction.txt").read_text(),
            "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": "Aoede"}}},
            "realtime_input_config": {
                "activity_handling": "START_OF_ACTIVITY_INTERRUPTS",
                "automatic_activity_detection": {"disabled": False,
                    "start_of_speech_sensitivity": "START_SENSITIVITY_LOW",
                    "end_of_speech_sensitivity": "END_SENSITIVITY_LOW",
                    "prefix_padding_ms": 200, "silence_duration_ms": 700}},
            "input_audio_transcription": {}, "output_audio_transcription": {},
            "tools": [{"function_declarations": [canvas, control_declaration(), visual_declaration(), drawing_declaration()]}]}


async def receive_turns(session, audio, emit, types, controls=None, drawing=None):
    drawing = drawing if drawing is not None else DrawingGuide()
    pending = {}
    try:
        await _receive_turns(session, audio, emit, types, controls, drawing, pending)
    finally:
        drawing.cancel_review()
        for task in pending.values():
            task.cancel()
        if pending:
            await asyncio.gather(*pending.values(), return_exceptions=True)


async def _receive_turns(session, audio, emit, types, controls, drawing, pending):
    controls = controls or LiveControls()
    turn = 1
    audio_received_turn = None
    last_transcript_at = None

    async def review_call(call):
        try:
            result = await asyncio.to_thread(drawing.handle, call.args,
                lambda kind, value, ignored: emit(kind, value, turn), turn)
            emit('drawing_result', {'status': result.get('status', 'error')}, turn)
            emit('review_finished', None, turn)
            emit('progress', 'Waiting for drawing guidance', turn)
            await session.send_tool_response(function_responses=[types.FunctionResponse(
                id=call.id, name=call.name, response=result, scheduling='WHEN_IDLE')])
        except asyncio.CancelledError:
            raise
        except Exception as error:
            emit('review_finished', None, turn)
            print(f'Drawing review task failed: {type(error).__name__}', flush=True)

    while True:
        async for message in session.receive():
            content = getattr(message, "server_content", None)
            if getattr(message, 'go_away', None):
                operation_event('provider_go_away', turn=turn)
            if content and getattr(content, 'generation_complete', False):
                operation_event('generation_complete', turn=turn)
            if content and getattr(content, 'turn_complete', False):
                reason = getattr(content, 'turn_complete_reason', None)
                if reason is not None:
                    operation_event('provider_turn_reason', turn=turn, finish_reason=str(reason)[:80])
            if content and getattr(content, "interrupted", False):
                await audio.interrupt()
                turn += 1
                emit("interrupt", None, turn)
                # A server message can also contain a new input transcription.
            if content:
                speech = getattr(content, "input_transcription", None)
                if speech and getattr(speech, "text", "").strip():
                    drawing.note_input(speech.text)
                    last_transcript_at = time.monotonic()
                    emit("input_activity", None, 0)
                    emit("progress", "Google heard speech", turn)
                    action = controls.transcript(speech.text, getattr(speech, "finished", False))
                    if action:
                        controls.apply(action)
                        if action == "sleep":
                            await audio.interrupt()
                            return
                        if action == "voice_only":
                            await pause_drawing(drawing)
                            for task in pending.values():
                                task.cancel()
                            emit('review_finished', None, turn)
                            emit("clear_visual", None, turn)
            if content and getattr(content, "interrupted", False):
                continue  # Discard any cancelled output bundled with this event.
            if getattr(message, "tool_call_cancellation", None):
                for identifier in getattr(message.tool_call_cancellation, 'ids', []) or []:
                    if identifier in pending:
                        drawing.cancel_review()
                        pending[identifier].cancel()
                        emit('review_finished', None, turn)
                await audio.interrupt()
                turn += 1
                emit("interrupt", None, turn)
                continue
            # A server event can contain audio and tools. Queue speech first.
            data = getattr(message, "data", None)
            if data:
                if audio_received_turn != turn:
                    audio_received_turn = turn
                    emit("progress", "Reply audio received", turn)
                    delay = round((time.monotonic()-last_transcript_at)*1000) if last_transcript_at is not None else -1
                    print(f"Live reply audio received: turn={turn} after_transcript_ms={delay}", flush=True)
                await audio.enqueue(data, turn)
            tool_call = getattr(message, "tool_call", None)
            if tool_call:
                responses = []
                visual_received = False
                for call in tool_call.function_calls or []:
                    operation_event('tool_called', turn=turn, tool=call.name if call.name in
                        ('drawing_guide', 'vector_canvas', 'show_visual', 'conversation_control') else 'unknown',
                        action=call.args.get('action') if isinstance(call.args, dict) and call.args.get('action') in
                        ('lookup','confirm','repeat','pause','sleep','voice_only','visuals') else None)
                    if call.name in ("vector_canvas", "show_visual"):
                        if drawing.active or (drawing.requested and drawing.attempt is None):
                            result = {'error': 'Drawing requests require drawing_guide: lookup the object first, then create only if needed. If a lesson is active, repeat or confirm its current step; pause only when asked to change activities.'}
                            responses.append(types.FunctionResponse(id=call.id, name=call.name, response=result,
                                                                   scheduling='WHEN_IDLE'))
                            continue
                        visual_received = True
                        emit("progress", "Preparing picture", turn)
                        scene = (Scene() if controls.voice_only else local_visual(call.args)
                                 if call.name == 'show_visual' else parse_scene(call.args))
                        print(f"Live visual received: accepted={len(scene.commands)} rejected={len(scene.rejected)} reasons={scene.rejected[:4]}", flush=True)
                        emit("scene", scene, turn)
                        result = {"accepted": len(scene.commands), "rejected": len(scene.rejected),
                                  "reasons": scene.rejected[:4], "fallback": scene.fallback}
                    elif call.name == 'drawing_guide':
                        action = call.args.get('action') if isinstance(call.args, dict) else None
                        if controls.voice_only:
                            result = {'error': 'Pictures are disabled. Ask whether the child wants pictures before starting a drawing lesson.'}
                        elif any(not task.done() for task in pending.values()) and action != 'pause':
                            result = {'status': 'review_pending', 'instruction': 'The drawing is still being checked. Wait for its result; do not issue another drawing call or teach yet.'}
                        elif ((getattr(drawing, 'prepares_lessons', False) and action == 'lookup') or
                              (getattr(drawing, 'reviewer', None) and action in ('lookup', 'preview'))):
                            for key in list(pending):
                                if pending[key].done():
                                    del pending[key]
                            pending[call.id] = asyncio.create_task(review_call(call))
                            continue
                        else:
                            emit('progress', 'Preparing drawing step', turn)
                            result = await asyncio.to_thread(drawing.handle, call.args, emit, turn)
                            if result.get('status') == 'paused':
                                for task in pending.values():
                                    task.cancel()
                                emit('review_finished', None, turn)
                            print(f'Live drawing guide: status={result.get("status", "error")}', flush=True)
                    elif call.name == "conversation_control":
                        action = call.args.get("action") if isinstance(call.args, dict) else None
                        if (drawing.active or drawing.reviewing) and action in ('sleep', 'voice_only') and not drawing.permits_exit():
                            responses.append(types.FunctionResponse(id=call.id, name=call.name, response={
                                'error': 'An unfinished drawing is active. I am done confirms the current step; use drawing_guide confirm with its step_token. Do not close or hide the lesson unless the child explicitly asks.'}))
                            continue
                        result = controls.apply(action)
                        if controls.reason == "sleep":
                            await audio.interrupt()
                            return  # Close now; no further billable farewell generation.
                        if controls.voice_only:
                            await pause_drawing(drawing)
                            for task in pending.values():
                                task.cancel()
                            emit('review_finished', None, turn)
                            emit("clear_visual", None, turn)
                    else:
                        result = {"error": "Unknown tool"}
                    # A tool-only reply needs speech; avoid duplicates after audio.
                    options = ({'scheduling': 'SILENT' if audio_received_turn == turn else 'WHEN_IDLE'}
                               if call.name in ('vector_canvas', 'show_visual') else
                               {'scheduling': 'WHEN_IDLE'} if call.name == 'drawing_guide' else {})
                    if options.get('scheduling') == 'WHEN_IDLE':
                        result['spoken_answer_needed'] = True
                    responses.append(types.FunctionResponse(id=call.id, name=call.name, response=result, **options))
                if responses:
                    await session.send_tool_response(function_responses=responses)
                    if visual_received and audio_received_turn != turn:
                        emit("progress", "Waiting for speech", turn)
            if content:
                transcription = getattr(content, "output_transcription", None)
                if transcription and getattr(transcription, "text", None):
                    emit("caption", transcription.text[:400], turn)
                if getattr(content, "turn_complete", False):
                    controls.input_text = ""
                    drawing.end_turn()
                    emit("turn_end", None, turn)
                    turn += 1
        # receive() covers one server turn; keep the session open for the next child turn.
        await asyncio.sleep(0)


async def pause_drawing(drawing):
    try:
        await asyncio.to_thread(drawing.pause)
    except StorageUnavailable:
        # Confirmed progress was committed before display advancement; a crashed or
        # unavailable shutdown can still resume an 'active' attempt from the DB.
        drawing.attempt = None
        print('Drawing pause unavailable; last confirmed progress remains saved', flush=True)


async def run_live(permission, env_path, emit, stop_event, *args, **kwargs):
    permission.require()
    observer = SessionTrace(permission.model)
    token = current_trace.set(observer)
    try:
        return await _run_live(permission, env_path, emit, stop_event, *args, _observer=observer, **kwargs)
    except asyncio.CancelledError:
        observer.reason = 'cancelled'
        raise
    except Exception as error:
        observer.reason = 'error'
        observer.error(error)
        raise
    finally:
        observer.finish()
        current_trace.reset(token)


async def _run_live(permission, env_path, emit, stop_event, source=None, sink=None,
                   *, client_factory=None, types_module=None, audio_factory=PulseAudio, idle_seconds=30,
                   ready_callback=None, _observer=None):
    permission.require()
    idle = IdleTimer(idle_seconds)
    reply = ReplyTimer()
    controls = LiveControls()
    drawing = DrawingGuide()
    last_visual_activity = 0
    request_started = last_transcript = None
    playing = False
    def session_emit(kind, value, turn=0):
        nonlocal last_visual_activity, request_started, last_transcript, playing
        _observer.observe(kind, turn)
        if kind == 'level': playing = True
        elif kind in ('audio_idle', 'interrupt'): playing = False
        if kind == 'interrupt':
            request_started = last_transcript = None
        if kind == 'drawing_result' and isinstance(value, dict):
            _observer.event('drawing_result', status=value.get('status'), turn=turn)
        # The child is listening during playback. Start the quiet countdown from
        # the last played chunk, not from the question that began a long story.
        if kind in ('audio_start', 'level', 'audio_idle'):
            idle.touch()
        if kind == "input_activity":
            idle.touch()
            now = time.monotonic()
            if now-last_visual_activity >= .2:
                emit("user_activity", None, 0)
                last_visual_activity = now
        if kind != "input_activity":
            if kind == 'review_finished':
                idle.touch()
                reply.request()
                emit(kind, value, turn)
                return
            if kind == 'progress' and value == 'Google heard speech':
                last_transcript = time.monotonic()
                if request_started is None:
                    request_started = last_transcript
                    _observer.event('reply_requested', turn=turn)
                reply.request()
            elif kind == 'progress' and value == 'Reply audio received':
                _observer.event('reply_audio_received', turn=turn,
                    wait_s=round(time.monotonic()-request_started, 2) if request_started is not None else None,
                    since_last_transcript_s=round(time.monotonic()-last_transcript, 2) if last_transcript is not None else None)
                request_started = last_transcript = None
                reply.received_audio()
            elif kind in ('scene', 'drawing_scene', 'drawing_image'):
                reply.visual()
            emit(kind, value, turn)
    audio = audio_factory(session_emit, source=source, sink=sink)
    # Fail on a missing/monitor microphone BEFORE creating any cloud connection.
    emit("status", "Checking microphone…", 0)
    _observer.stage = 'microphone_validate'
    await audio.validate()
    print("Live microphone validated", flush=True)
    _observer.stage = 'client_setup'
    key = read_api_key(permission, Path(env_path))
    if client_factory is None:
        from google import genai
        from google.genai import types
        client_factory, types_module = genai.Client, types
    client = client_factory(api_key=key)
    drawing.pipeline = ImageLessonPipeline(client, drawing.store)
    _observer.event('model_config', operation='drawing_image', model=drawing.pipeline.image_model)
    _observer.event('model_config', operation='drawing_review_and_research', model=drawing.pipeline.review_model)
    key = ""
    tasks = []
    try:
        async def session_work():
            emit("status", "Connecting…", 0)
            print("Live connection starting", flush=True)
            _observer.stage = 'cloud_connect'
            async with AsyncExitStack() as stack:
                try:
                    session = await asyncio.wait_for(stack.enter_async_context(
                        client.aio.live.connect(model=permission.model, config=live_config())), 20)
                except asyncio.TimeoutError:
                    raise RuntimeError("Live connection timed out") from None
                print("Live connected", flush=True)
                _observer.stage = 'connected'
                _observer.event('connected')
                if ready_callback:
                    emit("status", "Getting ready…", 0)
                    await ready_callback()
                    print("Live readiness cue finished", flush=True)
                idle.touch()
                emit("status", "Listening", 0)
                tasks.extend([asyncio.create_task(audio.capture(session, types_module.Blob), name='microphone_upload'),
                              asyncio.create_task(audio.playback(), name='speaker_playback'),
                              asyncio.create_task(receive_turns(session, audio, session_emit, types_module, controls, drawing), name='server_receive')])
                print("Live audio streaming started", flush=True)
                async def stop_when_requested():
                    next_sample = 0
                    while not stop_event.is_set():
                        reviewing = drawing.reviewing and time.monotonic() < drawing.review_deadline
                        if time.monotonic() >= next_sample:
                            queue = getattr(audio, 'queue', None)
                            size = queue.qsize() if queue is not None else 0
                            _observer.queue_peak = max(_observer.queue_peak, size, getattr(audio, 'queue_peak', 0))
                            _observer.event('session_heartbeat', queue_chunks=size,
                                audio_chunks=_observer.chunks, waiting_reply=reply.pending, drawing_busy=reviewing, playing=playing)
                            next_sample = time.monotonic()+2
                        if reply.expired() and not reviewing:
                            print("Live reply audio timed out", flush=True)
                            emit("status", "Reply did not arrive · please ask again", 0)
                            controls.reason = "response_timeout"
                            return
                        if not reviewing and not reply.pending and (drawing.quiet_expired() if drawing.active else idle.expired()):
                            print("Live inactivity limit reached", flush=True)
                            emit("status", "Resting", 0)
                            controls.reason = "idle"
                            return
                        await asyncio.sleep(.1)
                tasks.append(asyncio.create_task(stop_when_requested(), name='session_watchdog'))
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    _observer.stage = task.get_name()
                    task.result()
        async def guarded_work():
            try:
                await session_work()
            except asyncio.TimeoutError as error:
                raise LiveTransportTimeout('Live transport timed out') from error
        # Zero disables the total-duration cutoff; inactivity and sleep still close it.
        await asyncio.wait_for(guarded_work(), timeout=permission.max_session_seconds or None)
    except asyncio.TimeoutError:
        print("Live session time limit reached", flush=True)
        emit("status", "Session finished", 0)
        controls.reason = "limit"
    finally:
        _observer.queue_peak = max(_observer.queue_peak, getattr(audio, 'queue_peak', 0))
        _observer.reason = controls.reason or ('stopped' if stop_event.is_set() else 'unexpected_end')
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await pause_drawing(drawing)
        await audio.close()
        await client.aio.aclose()
        if callable(getattr(client, 'close', None)):
            client.close()
        print("Live connection closed", flush=True)
        if controls.reason:
            emit("session_notice", controls.reason, 0)
        emit("stopped", "Live session closed. No automatic reconnect.", 0)
