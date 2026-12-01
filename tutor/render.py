"""Warm 640x480 vector canvas; explanations are spoken, never shown as text."""
import math
import pygame
from .protocol import warm_rgb
from .face import Face

BACKGROUND = "#241F19"
MUTED = "#9B886F"


def color(value):
    return pygame.Color(*warm_rgb(value))


def canvas_point(p):
    return round(57.6+p[0]*.82), round(43.2+p[1]*.82)


def draw_shapes(canvas, frame):
    """Shared by the display and offscreen visual review; no font/display setup."""
    canvas.fill(BACKGROUND)
    canvas.set_clip(pygame.Rect(24, 64, 592, 370))
    for shape in frame.shapes.values():
        points = [canvas_point(point) for point in shape.points]
        if shape.fill and len(points) >= 3:
            pygame.draw.polygon(canvas, color(shape.color), points)
        elif len(points) >= 2:
            pygame.draw.lines(canvas, color(shape.color), shape.closed, points, max(1, round(shape.width)))
    canvas.set_clip(None)


class Renderer:
    def __init__(self):
        pygame.font.init()
        self.canvas = pygame.Surface((640, 480))
        self.small = pygame.font.SysFont("DejaVu Sans", 12)
        self.status_font = pygame.font.SysFont("DejaVu Sans", 17)
        self.large = pygame.font.SysFont("DejaVu Sans", 100)
        self.face = Face()
        self.scale = .82
        self.offset = (320 - 640*self.scale/2, 240 - 480*self.scale/2)

    def point(self, p):
        return canvas_point(p)

    def standby(self, seconds=0, *, ready=False, awake=False, live_enabled=False, offline_enabled=False, phrase="Libby", unavailable=False, level=0, notice=False):
        self.canvas.fill(BACKGROUND)
        state = ('speaking' if level > .015 else 'unavailable' if unavailable or notice
                 else 'listening' if awake else 'ready' if ready else 'connecting')
        self.face.draw(self.canvas, seconds, state, level)
        hint = f'Say “{phrase}”' if ready else "Voice wake is getting ready"
        if unavailable:
            hint = "Microphone or wake setup unavailable"
        if notice:
            hint = "Conversation unavailable · please try again"
        text = self.small.render(hint, True, MUTED)
        self.canvas.blit(text, text.get_rect(center=(320,417)))
        footer = "Online tutor is off · local wake only" if not live_enabled else "Sleeping · no cloud session"
        if awake and not live_enabled:
            footer = "Wake heard · online tutor is still off"
        if offline_enabled:
            import os
            footer = ("Offline tutor · Gemma · English / Tamil" if os.environ.get('TUTOR_BACKEND') == 'gemma'
                      else "Offline tutor · Qwen · ready to talk")
        text = self.small.render(footer, True, MUTED)
        self.canvas.blit(text,(24,455))
        return self.canvas

    def draw(self, frame, *, image=None, cue="", title="", period="explore", level=0, seconds=0, live=False, status="", face_state="listening", busy=False, waiting_seconds=0):
        # cue/title/period stay API-compatible but are deliberately not rendered.
        draw_shapes(self.canvas, frame)
        self.canvas.set_clip(pygame.Rect(24,64,592,370))
        for point in frame.particles:
            pygame.draw.circle(self.canvas, color(frame.particle_color), self.point(point), 3)
        # Face is the voice-only/fallback view; illustrations always get the stage.
        if not (image is not None or frame.shapes or frame.particles or frame.text):
            self.face.draw(self.canvas, seconds, face_state, level)
        if image is not None:
            self.canvas.blit(image, (0, 0))
        if frame.text and len(frame.text) <= 4 and not any(c.isspace() for c in frame.text):
            surface = self.large.render(frame.text, True, color(frame.text_color))
            self.canvas.blit(surface, surface.get_rect(center=(320,240)))
        self.canvas.set_clip(None)
        if busy:
            for index, x in enumerate((303, 320, 337)):
                radius = 3+round(1.5*(1+math.sin(seconds*4-index*.9)))
                pygame.draw.circle(self.canvas, MUTED, (x, 420), radius)
        # Parent-facing status sits away from the persistent top-right Wi-Fi badge.
        footer = (status or "Listening") if live else (status or "Offline demo · listening off")
        if busy:
            footer += f" · {int(waiting_seconds)}s"
            if waiting_seconds >= 8:
                footer += " · still waiting"
        font = self.status_font if live else self.small
        surface = font.render(footer[:65], True, MUTED)
        self.canvas.blit(surface, (24,450 if live else 455))
        return self.canvas
