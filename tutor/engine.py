"""Deterministic, bounded animation state, independent of Pygame and the network."""
from dataclasses import dataclass, field
import math
import random

from .protocol import DRAW, TRANSFORM, WIDTH, HEIGHT, Scene


@dataclass
class Shape:
    points: list[tuple[float, float]]
    color: str = "ink"
    width: int = 3
    closed: bool = False
    fill: bool = False


@dataclass
class Frame:
    shapes: dict[str, Shape] = field(default_factory=dict)
    particles: list[tuple[float, float]] = field(default_factory=list)
    particle_color: str = "blue"
    text: str = ""
    text_color: str = "ink"
    ring: bool = False
    ring_color: str = "green"


def center(points):
    return ((min(x for x, _ in points) + max(x for x, _ in points)) / 2,
            (min(y for _, y in points) + max(y for _, y in points)) / 2)


def progress(command, elapsed):
    duration = command.get("duration_ms", 0)
    return min(1.0, max(0.0, (elapsed - command["start_ms"]) / duration)) if duration else 1.0


def create_shape(command, elapsed):
    c, kind = command, command["primitive"]
    closed, fill = c.get("closed", False), c.get("fill", False)
    if kind in ("draw_curve", "draw_path", "draw_line", "draw_arrow"):
        points = [tuple(p) for p in c["points"]]
        if kind == 'draw_curve':
            # Cubic Bezier: sample a bounded 64 segments, independently of how
            # few control points the child/model uses to describe the stroke.
            controls = points
            points = []
            for index in range(65):
                t = index/64
                weights = ((1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t*t, t**3)
                points.append(tuple(sum(w*p[axis] for w, p in zip(weights, controls)) for axis in (0, 1)))
        if kind == "draw_arrow":
            (x1, y1), (x2, y2) = points
            angle = math.atan2(y2 - y1, x2 - x1)
            size = min(15, math.hypot(x2 - x1, y2 - y1) / 3)
            points += [(x2 - size * math.cos(angle - .5), y2 - size * math.sin(angle - .5)), (x2, y2),
                       (x2 - size * math.cos(angle + .5), y2 - size * math.sin(angle + .5))]
        if c["duration_ms"]:
            amount = progress(c, elapsed) * (len(points) - 1)
            index = min(int(amount), len(points) - 2)
            partial = amount - index
            points = points[:index + 1] + [(points[index][0] + (points[index + 1][0] - points[index][0]) * partial,
                                           points[index][1] + (points[index + 1][1] - points[index][1]) * partial)]
            if progress(c, elapsed) < 1:
                closed, fill = False, False
    elif kind == "draw_circle":
        points = [(c["x"] + c["radius"] * math.cos(i * math.tau / 64), c["y"] + c["radius"] * math.sin(i * math.tau / 64)) for i in range(64)]
        closed = True
    elif kind == "draw_rectangle":
        x, y, w, h = c["x"], c["y"], c["w"], c["h"]
        points, closed = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True
    else:  # Wave is a finite, reusable primitive, not generated code.
        t = (elapsed - c["start_ms"]) / 1000
        points = [(c["x"] + c["w"] * i / 63,
                   c["y"] + c.get("amplitude", 35) * math.sin(math.tau * (c.get("cycles", 2) * i / 63 - t * c.get("speed", 0.5)))) for i in range(64)]
    return Shape(points, c.get("color", "ink"), int(c.get("width", 3)), closed, fill)


def transform(shape, command, elapsed):
    c, kind = command, command["primitive"]
    p = progress(c, elapsed)
    cx, cy = center(shape.points)
    if kind == "translate_object":
        dx, dy = c.get("move_x", 0) * p, c.get("move_y", 0) * p
        shape.points = [(x + dx, y + dy) for x, y in shape.points]
    elif kind == "rotate_object":
        angle = math.radians(c["angle_deg"] * p)
        shape.points = [(cx + (x-cx)*math.cos(angle) - (y-cy)*math.sin(angle), cy + (x-cx)*math.sin(angle) + (y-cy)*math.cos(angle)) for x, y in shape.points]
    elif kind in ("scale_object", "flap"):
        sx = sy = 1 + (c.get("factor", 1) - 1) * p
        if kind == "flap":
            sx = 1
            seconds = min(elapsed - c["start_ms"], c["duration_ms"]) / 1000
            sy = 1 - c.get("amplitude", .35) * (1 + math.sin(math.tau * c.get("speed", 1) * seconds)) / 2
        shape.points = [(cx + (x-cx)*sx, cy + (y-cy)*sy) for x, y in shape.points]
    elif kind == "orbit":
        angle = math.radians(c.get("angle_deg", 0)) + math.tau * c.get("turns", 1) * p
        dx, dy = c["cx"] + c["radius"]*math.cos(angle)-cx, c["cy"] + c["radius"]*math.sin(angle)-cy
        shape.points = [(x + dx, y + dy) for x, y in shape.points]


class Particles:
    def __init__(self, command):
        self.c = command
        self.rng = random.Random(7)
        count = command.get("count", 80)
        columns = math.ceil(math.sqrt(count * 4/3))
        rows = math.ceil(count / columns)
        self.anchors = [(120 + (i % columns) * 400/max(1, columns-1), 100 + (i//columns)*280/max(1, rows-1)) for i in range(count)]
        self.xy = [list(p) for p in self.anchors]
        speed = command.get("speed", 30)
        self.velocity = [(speed * math.cos(a), speed * math.sin(a)) for a in [self.rng.random()*math.tau for _ in range(count)]]

    def advance(self, dt, elapsed):
        speed, wind = self.c.get("speed", 30), self.c.get("wind", [0, 0])
        if speed <= 5 and wind == [0, 0]:
            self.xy = [[x + speed * math.sin(elapsed*4+i), y + speed * math.cos(elapsed*3+i)] for i, (x, y) in enumerate(self.anchors)]
            return
        random_force = self.c.get("randomness", .5) * 90
        for i, (x, y) in enumerate(self.xy):
            vx, vy = self.velocity[i]
            vx += (wind[0] + self.rng.uniform(-random_force, random_force)) * dt
            vy += (wind[1] + self.rng.uniform(-random_force, random_force)) * dt
            magnitude = math.hypot(vx, vy)
            if magnitude > 180:
                vx, vy = vx * 180/magnitude, vy * 180/magnitude
            x, y = x + vx*dt, y + vy*dt
            if x < 12 or x > WIDTH-12:
                vx = -vx
            if y < 12 or y > HEIGHT-12:
                vy = -vy
            self.xy[i] = [min(WIDTH-12, max(12, x)), min(HEIGHT-12, max(12, y))]
            self.velocity[i] = (vx, vy)


class Engine:
    def __init__(self):
        self.load(Scene())

    def load(self, scene):
        self.scene = scene
        self.particle_system = None
        self.particle_index = None
        self.last_ms = 0

    def frame(self, elapsed_ms):
        elapsed_ms = max(0, min(120000, float(elapsed_ms)))
        frame = Frame(ring=self.scene.fallback)
        field_index = None
        for index, c in enumerate(self.scene.commands):
            if elapsed_ms < c["start_ms"]:
                continue
            try:
                kind = c["primitive"]
                if kind == "clear":
                    frame = Frame(ring=self.scene.fallback)
                    field_index = None
                elif kind in DRAW:
                    frame.shapes[c["id"]] = create_shape(c, elapsed_ms)
                elif kind in TRANSFORM:
                    transform(frame.shapes[c["id"]], c, elapsed_ms)
                elif kind == "particle_field":
                    field_index = index
                elif kind == "focus_text":
                    frame.text, frame.text_color = c["text"], c.get("color", "ink")
                elif kind == "audio_ring":
                    frame.ring = True
                    frame.ring_color = c.get("color", "green")
            except (KeyError, ValueError, ArithmeticError):
                frame.shapes.pop(c.get("id"), None)
                frame.ring = True
        for identifier, shape in list(frame.shapes.items()):
            if any(not math.isfinite(x+y) or not 0 <= x <= WIDTH or not 0 <= y <= HEIGHT for x, y in shape.points):
                del frame.shapes[identifier]
                frame.ring = True
        if field_index is not None:
            command = self.scene.commands[field_index]
            if field_index != self.particle_index or elapsed_ms < self.last_ms:
                self.particle_system = Particles(command)
                self.particle_index = field_index
            self.particle_system.advance(min(.05, max(0, (elapsed_ms-self.last_ms)/1000)), elapsed_ms/1000)
            frame.particles = self.particle_system.xy
            frame.particle_color = command.get("color", "blue")
        self.last_ms = elapsed_ms
        return frame
