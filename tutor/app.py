"""Native tutor: quiet standby by default, local wake, explicitly gated cloud sessions."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import time
import urllib.request

from .engine import Engine
from .protocol import Scene, parse_scene
from .safety import LivePermission, install_offline_network_guard
from .demos import DEMOS, demo_payload
from .display_state import is_fullscreen


class Events:
    def __init__(self):
        self.queue = queue.Queue(maxsize=256)

    def emit(self, kind, value, turn=0):
        try:
            self.queue.put_nowait((kind,value,turn))
        except queue.Full:
            if kind == "level":
                return
            # Never allow a network producer to grow unbounded or strand rendering.
            raise RuntimeError("Render event queue is full")


class Timeline:
    def __init__(self):
        self.engine = Engine()
        self.turn = 0
        self.anchor = None
        self.visual_anchor = None
        self.level = 0
        self.status = "Connecting…"
        self.caption = ""
        self.pending = {}
        self.playing = False
        self.last_input_at = None
        self.response_stage = ""
        self.stage_at = None
        self.status_at = None
        self.drawing_scene = None
        self.drawing_image = None
        self.drawing_progress = 'Preparing your drawing'
        self.drawing_status = ''
        self.review_started_at = None

    def visual_elapsed(self, now):
        return max(0, (now-self.visual_anchor)*1000) if self.visual_anchor is not None else 0

    def activity(self, now):
        """Observed progress only; a quiet wait does not prove model reasoning."""
        if self.review_started_at is not None and not self.playing:
            return self.drawing_progress, True, max(0, now-self.review_started_at)
        if self.last_input_at is not None:
            elapsed = max(0, now-self.last_input_at)
            if elapsed <= .8:
                return "Hearing you", False, 0
            return self.response_stage or "Waiting for reply", True, elapsed
        if self.response_stage and not self.playing:
            return self.response_stage, True, max(0, now-self.stage_at)
        busy = self.status.startswith(("Connecting", "Checking microphone", "Getting ready"))
        elapsed = max(0, now-self.status_at) if busy and self.status_at is not None else 0
        return self.status, busy, elapsed

    def face_state(self, now):
        if self.level > .015:
            return "speaking"
        if self.status.startswith("Connecting"):
            return "connecting"
        if self.activity(now)[1]:
            return "thinking"
        return "listening"

    def activate(self, turn):
        if turn != self.turn:
            self.turn, self.anchor, self.caption = turn, None, ""
            self.visual_anchor = None
            self.engine.load(self.pending.pop(turn, self.drawing_scene or Scene()))
            self.caption = self.engine.scene.audio_cue
            self.pending = {key: scene for key, scene in self.pending.items() if key > turn}

    def event(self, kind, value, turn, now):
        if kind == 'drawing_progress':
            self.drawing_progress = value
            return
        if kind in ('review_started', 'review_finished'):
            self.review_started_at = now if kind == 'review_started' else None
            if kind == 'review_started':
                self.drawing_progress = 'Checking drawing quality'
            return
        if kind == "user_activity":
            if self.last_input_at is None or now-self.last_input_at > 1.2:
                self.response_stage = ""
            self.last_input_at = now
            return
        if kind in ("status", "stopped"):
            self.status = value
            self.status_at = now
            if kind == "stopped":
                self.review_started_at = None
                self.level = 0
                self.last_input_at, self.response_stage = None, ""
            return
        if kind == "clear_visual":
            self.drawing_image = None
            self.drawing_scene, self.drawing_status = None, ''
            self.visual_anchor = None
            self.pending.clear()
            self.engine.load(Scene())
            self.caption = ""
            return
        if turn < self.turn:
            return
        if kind == 'drawing_image':
            import io
            import pygame
            self.drawing_image = pygame.image.load(io.BytesIO(value), 'lesson.png')
            self.drawing_scene = None
            self.pending.clear()
            self.activate(turn)
            self.engine.load(Scene())
            return
        if kind == 'drawing_status':
            self.drawing_status = value
            if not self.playing:
                self.status = value
            return
        if kind == 'drawing_scene':
            self.drawing_image = None
            self.drawing_scene = value
            self.pending.clear()
            kind = 'scene'
        elif kind == 'scene':
            self.drawing_image = None
            # Once a completed lesson gives way to another illustration, do not
            # resurrect its pinned image on a later speech-only reply.
            self.drawing_scene, self.drawing_status = None, ''
        if kind == "progress":
            if (self.anchor is None or self.last_input_at is not None) and (not self.playing or self.last_input_at is not None):
                self.response_stage, self.stage_at = value, now
        elif kind == "scene":
            if turn > self.turn and self.playing:
                if len(self.pending) < 8:
                    self.pending[turn] = value
            else:
                self.activate(turn)
                self.engine.load(value)
                self.visual_anchor = now
                self.caption = value.audio_cue
        elif kind == "audio_start":
            self.last_input_at = None
            self.response_stage = ""
            self.activate(turn)
            self.anchor = value["time"]
            if self.visual_anchor is None:
                self.visual_anchor = self.anchor
            self.playing = True
            self.status = "Listen and observe"
        elif kind == "audio_idle" and turn == self.turn:
            self.playing = False
            self.level = 0
            self.status = self.drawing_status or "Your turn · take your time"
            if self.pending:
                # A non-blocking visual-only turn may never produce audio_start.
                self.activate(min(self.pending))
                self.visual_anchor = now
        elif kind == "level" and turn == self.turn:
            self.level = value
        elif kind == "caption" and turn == self.turn and not self.engine.scene.audio_cue:
            self.caption = (self.caption + value)[-400:]
        elif kind == "interrupt":
            self.visual_anchor = None
            self.last_input_at, self.response_stage = None, ""
            self.turn = turn
            self.pending.clear()
            self.playing = False
            self.engine.load(self.drawing_scene or Scene())
            self.level, self.anchor, self.caption = 0, None, ""
            self.status = "Listening"
        elif kind == "turn_end" and not self.playing:
            if turn in self.pending:
                self.activate(turn)
            if turn == self.turn and self.anchor is None:
                self.anchor = now


def wifi_monitor(stop, state, offline=False):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while not stop.is_set():
        try:
            with opener.open("http://127.0.0.1:8090/api/status", timeout=2) as response:
                status = json.load(response)
                requested = not offline
                if offline:
                    try:
                        marker = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000")) / "orangepi-tutor-wifi-request"
                        requested = float(marker.read_text()) > time.time()
                    except (OSError, ValueError):
                        requested = False
                state["needs_setup"] = bool(requested and status.get("hotspot") and not status.get("connected"))
        except (OSError, ValueError):
            pass
        stop.wait(2)


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("standby", "demo", "live", "offline"), default="standby")
    parser.add_argument("--allow-billable-api", action="store_true", help="Explicitly permit potentially charged wake-triggered requests.")
    parser.add_argument("--model", default="", help="Explicit supported Gemini Live model; required for live mode.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-session-seconds", type=int, default=120,
                        help="Total session limit in seconds; 0 disables the limit in live mode.")
    parser.add_argument("--single-live-session", action="store_true", help="Exit after the first Live attempt, including errors; never reconnect.")
    parser.add_argument("--source", help="Physical PulseAudio microphone source")
    parser.add_argument("--sink", help="PulseAudio speaker sink")
    parser.add_argument("--windowed", action="store_true")
    parser.add_argument("--demo-index", type=int, default=0)
    parser.add_argument("--duration", type=float, default=0, help="Exit after this many seconds; zero runs indefinitely.")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--silent", action="store_true", help="Disable local narration and wake acknowledgement")
    parser.add_argument("--wake-phrase", default="libby")
    parser.add_argument("--idle-seconds", type=int, default=30, choices=range(10,61))
    return parser.parse_args(argv)


def restore_display(pygame, flags):
    screen = pygame.display.set_mode((640,480),flags)
    if flags & pygame.FULLSCREEN:
        from pygame._sdl2.video import Window
        window = Window.from_display_module()
        # Force a fresh WM transition: XFCE can discard the initial fullscreen
        # request during login while SDL still believes it is fullscreen.
        window.set_windowed()
        window.restore()
        window.position = (0,0)
        window.show()
        window.set_fullscreen()
        window.focus()
    return screen


def main(argv=None):
    args = arguments(argv)
    permission = LivePermission(args.mode == "live", args.allow_billable_api, args.model, args.max_session_seconds)
    if args.mode == "live":
        permission.require()  # Before Pygame, credentials, SDK imports, or audio.
        from .monitor import record
        from .image_lessons import IMAGE_MODEL, REVIEW_MODEL
        record('app_started', model=args.model)
        for role, model in (
                ('voice', args.model),
                ('drawing_image', os.environ.get('TUTOR_DRAWING_IMAGE_MODEL', IMAGE_MODEL)),
                ('drawing_review_and_research', os.environ.get('TUTOR_DRAWING_REVIEW_MODEL', REVIEW_MODEL))):
            record('model_config', operation=role, model=model)
    else:
        install_offline_network_guard()
    if args.headless:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        os.environ["SDL_AUDIODRIVER"] = "dummy"
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    os.environ["SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS"] = "0"
    import pygame
    from .render import Renderer
    pygame.display.init()
    pygame.font.init()
    flags = 0 if args.windowed or args.headless else pygame.FULLSCREEN
    screen = restore_display(pygame, flags)
    pygame.display.set_caption("Little Discoveries — Montessori Guide")
    pygame.mouse.set_visible(False)
    renderer, timeline, events = Renderer(), Timeline(), Events()
    clock, stop = pygame.time.Clock(), threading.Event()
    wifi_state = {"needs_setup": False}
    if not args.headless:
        threading.Thread(target=wifi_monitor, args=(stop,wifi_state,args.mode=="offline"), daemon=True).start()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    worker = None
    session_stop = threading.Event()
    wake_listener = None
    wake_ready, wake_unavailable = False, False
    acknowledged_until = 0
    notice_until = 0
    if args.mode != "demo" and not args.headless:
        from .wake import WakeListener
        wake_listener = WakeListener(events.emit,args.wake_phrase,args.source or "Tutor_USB_Mic")
        wake_listener.start()
    narrator = None
    if not args.headless and not args.silent:
        from .narration import Narrator
        narrator = Narrator(args.sink)
    def begin_conversation():
        nonlocal worker, session_stop, timeline, wake_ready
        if args.mode not in ("live", "offline") or worker is not None:
            return
        if wake_listener:
            wake_listener.close()
        wake_ready = False
        session_stop = threading.Event()
        timeline = Timeline()
        async def ready():
            if narrator:
                from .narration import WAKE_REPLY
                await asyncio.to_thread(narrator.speak_and_wait, WAKE_REPLY)
        def live_worker():
            try:
                if args.mode == "offline":
                    from .offline import run_offline
                    run_offline(events.emit, session_stop, args.source, args.sink,
                                args.idle_seconds, args.max_session_seconds)
                else:
                    from .live import run_live
                    from .echo import conversation_devices
                    source, sink, echo_ready = conversation_devices(args.source, args.sink)
                    if not echo_ready:
                        raise RuntimeError("Paired echo-cancel devices are required for Live conversation")
                    asyncio.run(run_live(permission, args.env_file, events.emit, session_stop,
                        source, sink, idle_seconds=args.idle_seconds, ready_callback=ready))
            except Exception as error:
                # Do not print provider errors, request headers, API keys, or transcripts.
                print("Conversation failed: " + type(error).__name__, flush=True)
                events.emit("session_notice", "error")
                events.emit("stopped", "Conversation unavailable · check microphone and configuration")
        worker = threading.Thread(target=live_worker, daemon=True)
        worker.start()
    start = time.monotonic()
    demo_index, hidden, picture = None, False, None
    scene_start = start
    next_display_check = 0
    next_visibility_check = 0
    try:
        while not stop.is_set():
            now = time.monotonic()
            elapsed = now-start
            requested_wake = False
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    stop.set()
                if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
                    if worker:
                        session_stop.set()
                    else:
                        requested_wake = True
            if not args.headless and now >= next_display_check:
                # Reassert after desktop power-manager startup; keep the panel lit.
                for command in (["xset","s","off"],["xset","s","noblank"],["xset","-dpms"]):
                    try:
                        subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
                    except (OSError,subprocess.SubprocessError):
                        pass
                next_display_check = now+60
            if args.duration and elapsed >= args.duration:
                break
            if wifi_state["needs_setup"] and not hidden:
                pygame.display.iconify()
                hidden = True
                if narrator:
                    narrator.close()
                session_stop.set()
                if wake_listener:
                    wake_listener.close()
                    wake_ready = False
            elif not wifi_state["needs_setup"] and hidden:
                screen = restore_display(pygame, flags)
                hidden = False
                demo_index = None
                if wake_listener and worker is None:
                    wake_listener.start()
            if not hidden and flags & pygame.FULLSCREEN and now >= next_visibility_check:
                if not is_fullscreen(pygame):
                    screen = restore_display(pygame, flags)
                next_visibility_check = now+2
            if args.mode == "demo":
                index = (args.demo_index + int(elapsed/16)) % len(DEMOS)
                if index != demo_index:
                    demo_index = index
                    scene_start = now
                    timeline.engine.load(parse_scene(demo_payload(index)))
                    if narrator and not hidden:
                        narrator.speak(timeline.engine.scene.audio_cue)
                anchor = narrator.anchor if narrator and narrator.anchor is not None else scene_start
                scene_elapsed = max(0, (now-anchor)*1000)
                timeline.level = narrator.level if narrator else 0
                title = DEMOS[index]["name"]
                cue = timeline.engine.scene.audio_cue
            else:
                for _ in range(256):
                    try:
                        event = events.queue.get_nowait()
                    except queue.Empty:
                        break
                    kind, value, turn = event
                    if kind == "wake":
                        requested_wake = True
                    elif kind == "wake_ready":
                        wake_ready, wake_unavailable = True, False
                    elif kind == "wake_unavailable":
                        wake_ready, wake_unavailable = False, True
                    elif kind == "session_notice" and narrator:
                        from .narration import SESSION_CUES
                        if value in SESSION_CUES:
                            narrator.speak(SESSION_CUES[value])
                        if value in ("error", "response_timeout"):
                            notice_until = now+6
                    elif kind == "wifi_setup" and args.mode == "offline":
                        marker = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000")) / "orangepi-tutor-wifi-request"
                        marker.write_text(str(time.time()+120))
                    else:
                        timeline.event(*event, now)
                if worker is not None and not worker.is_alive():
                    worker = None
                    if args.single_live_session and args.mode == "live":
                        stop.set()
                        continue
                    timeline = Timeline()
                    requested_wake = False
                    if wake_listener and not hidden:
                        wake_listener.start()
                if requested_wake and not hidden and worker is None:
                    acknowledged_until = now+3
                    if narrator and args.mode == "standby":
                        from .narration import WAKE_REPLY
                        narrator.speak(WAKE_REPLY)
                    begin_conversation()
                scene_elapsed = timeline.visual_elapsed(now)
                timeline.level *= .94
                title, cue = "Let’s explore", timeline.caption or "Take your time. What are you wondering about?"
            try:
                frame = timeline.engine.frame(scene_elapsed)
            except (ValueError, ArithmeticError, TypeError):
                timeline.engine.load(Scene())
                frame = timeline.engine.frame(0)
            voice_level = max(timeline.level, narrator.level if narrator else 0)
            expression = "speaking" if voice_level > .015 else timeline.face_state(now)
            activity, busy, waiting_seconds = timeline.activity(now)
            picture = renderer.draw(frame, cue=cue, title=title,
                image=timeline.drawing_image,
                period=timeline.engine.scene.period, level=voice_level, seconds=elapsed, face_state=expression,
                busy=busy if args.mode in ("live", "offline") else False, waiting_seconds=waiting_seconds,
                live=args.mode in ("live", "offline"), status=activity if args.mode in ("live", "offline") else
                ("Offline demo · speaker unavailable" if narrator and narrator.failed else ""))
            if args.mode != "demo" and worker is None:
                picture = renderer.standby(elapsed,ready=wake_ready,awake=now<acknowledged_until,
                    live_enabled=args.mode=="live",offline_enabled=args.mode=="offline",
                    phrase=args.wake_phrase.title(),unavailable=wake_unavailable,
                    level=narrator.level if narrator else 0,notice=now<notice_until)
            if not hidden:
                screen.blit(picture, (0,0))
                pygame.display.flip()
            clock.tick(15 if args.mode != "demo" and worker is None else 30)
        if args.screenshot and picture is not None:
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            pygame.image.save(picture, str(args.screenshot))
    finally:
        stop.set()
        session_stop.set()
        if wake_listener:
            wake_listener.close()
        if narrator:
            narrator.close()
        if worker:
            worker.join(timeout=5)
        pygame.quit()


if __name__ == "__main__":
    main()
