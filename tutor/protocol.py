"""Validate model data without executing code, loading URLs, or accessing files."""
from dataclasses import dataclass, field
import json
import math
import re

WIDTH, HEIGHT = 640, 480
MAX_COMMANDS, MAX_OBJECTS, MAX_POINTS, MAX_PARTICLES = 64, 24, 15, 240
COLORS = {"red": "#C77860", "amber": "#C8A268", "yellow": "#C8A268",
          "green": "#A0A17B", "ink": "#B9A487", "blue": "#A0A17B", "white": "#B9A487"}


def warm_rgb(value):
    """Mute and warm even arbitrary model hex colors; blue/white alias sage/tan.

    This enforces a display preference, not a medical eye-protection claim.
    """
    raw = COLORS.get(value, value)
    red, green, blue = (int(raw[i:i+2], 16) for i in (1, 3, 5))
    red, green, blue = min(200, max(90, red)), min(170, max(60, green)), min(140, max(45, blue))
    return red, green, min(blue, red, green)
DRAW = {"draw_curve", "draw_path", "draw_circle", "draw_line", "draw_arrow", "draw_rectangle", "wave"}
TRANSFORM = {"translate_object", "rotate_object", "scale_object", "orbit", "flap"}
PRIMITIVES = sorted(DRAW | TRANSFORM | {"particle_field", "focus_text", "audio_ring", "clear"})
COMMON = {"primitive", "id", "start_ms", "duration_ms"}
FIELDS = {
    "draw_curve": {"points", "closed", "fill", "color", "width"},
    "draw_path": {"points", "closed", "fill", "color", "width"},
    "draw_circle": {"x", "y", "radius", "fill", "color", "width"},
    "draw_rectangle": {"x", "y", "w", "h", "fill", "color", "width"},
    "draw_line": {"points", "color", "width"},
    "draw_arrow": {"points", "color", "width"},
    "wave": {"x", "y", "w", "amplitude", "cycles", "speed", "color", "width"},
    "translate_object": {"move_x", "move_y"}, "rotate_object": {"angle_deg"},
    "scale_object": {"factor"}, "orbit": {"cx", "cy", "radius", "angle_deg", "turns"},
    "flap": {"speed", "amplitude"},
    "particle_field": {"count", "speed", "randomness", "wind", "color"},
    "focus_text": {"text", "color"}, "audio_ring": {"color"}, "clear": set(),
}


class InvalidPayload(ValueError):
    pass


@dataclass
class Scene:
    commands: list[dict] = field(default_factory=list)
    audio_cue: str = ""
    period: str = "explore"
    rejected: list[str] = field(default_factory=list)

    @property
    def fallback(self):
        return bool(self.rejected) or not self.commands


def number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise InvalidPayload("number outside permitted bounds")
    return value


def bounded_text(value, maximum):
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise InvalidPayload("invalid text")
    return value


def validate_command(raw):
    if not isinstance(raw, dict) or raw.get("primitive") not in FIELDS:
        raise InvalidPayload("unknown primitive")
    kind = raw["primitive"]
    if set(raw) - COMMON - FIELDS[kind]:
        raise InvalidPayload("unknown command field")
    item = dict(raw)
    item["start_ms"] = number(raw.get("start_ms", 0), 0, 60000)
    item["duration_ms"] = number(raw.get("duration_ms", 0), 0, 30000)
    if item["start_ms"] + item["duration_ms"] > 60000:
        raise InvalidPayload("timeline too long")
    if kind in DRAW | TRANSFORM:
        if not isinstance(raw.get("id"), str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}", raw["id"]):
            raise InvalidPayload("invalid object id")
    if "color" in raw:
        color = raw["color"]
        if not isinstance(color, str) or not (color in COLORS or re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            raise InvalidPayload("invalid color")
    for boolean in ("closed", "fill"):
        if boolean in raw and type(raw[boolean]) is not bool:
            raise InvalidPayload("invalid boolean")
    if "width" in raw:
        number(raw["width"], 1, 8)
    if kind in ("draw_curve", "draw_path", "draw_line", "draw_arrow"):
        points = raw.get("points")
        if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
            raise InvalidPayload("paths need 2–15 points")
        if kind == 'draw_curve' and len(points) != 4:
            raise InvalidPayload('curves need four points: start, two controls, end')
        if kind in ('draw_line', 'draw_arrow') and len(points) != 2:
            raise InvalidPayload("lines and arrows need two points")
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise InvalidPayload("invalid coordinate pair")
            number(point[0], 0, WIDTH)
            number(point[1], 0, HEIGHT)
    limits = {
        "x": (0, WIDTH), "y": (0, HEIGHT), "cx": (0, WIDTH), "cy": (0, HEIGHT),
        "radius": (1, 220), "w": (1, WIDTH), "h": (1, HEIGHT),
        "move_x": (-WIDTH, WIDTH), "move_y": (-HEIGHT, HEIGHT), "angle_deg": (-720, 720),
        "factor": (0.05, 5), "turns": (-8, 8), "speed": (0, 120),
        "amplitude": (0, 120), "cycles": (0.25, 8), "randomness": (0, 1),
    }
    for name, bounds in limits.items():
        if name in raw:
            number(raw[name], *bounds)
    required = {"draw_circle": {"x", "y", "radius"}, "draw_rectangle": {"x", "y", "w", "h"},
                "wave": {"x", "y", "w"}, "rotate_object": {"angle_deg"}, "scale_object": {"factor"},
                "orbit": {"cx", "cy", "radius"}, "focus_text": {"text"}}
    if required.get(kind, set()) - raw.keys():
        raise InvalidPayload("required parameter missing")
    if kind == "translate_object" and not ({"move_x", "move_y"} & raw.keys()):
        raise InvalidPayload("translation needs a displacement")
    if kind in TRANSFORM and not item["duration_ms"]:
        raise InvalidPayload("animation needs a positive duration")
    if kind == "flap" and raw.get("amplitude", 0.35) > 0.9:
        raise InvalidPayload("flap amplitude must be at most 0.9")
    if kind == "particle_field":
        count = raw.get("count", 80)
        if type(count) is not int or not 1 <= count <= MAX_PARTICLES:
            raise InvalidPayload("too many particles")
        wind = raw.get("wind", [0, 0])
        if not isinstance(wind, list) or len(wind) != 2:
            raise InvalidPayload("invalid wind")
        for component in wind:
            number(component, -100, 100)
    if kind == "focus_text":
        focus = bounded_text(raw["text"], 4)
        if not focus or any(char.isspace() for char in focus):
            raise InvalidPayload("focus must be one tiny word, number, or symbol")
    return item


def parse_scene(payload) -> Scene:
    try:
        if isinstance(payload, (str, bytes)):
            if len(payload) > 32768:
                raise InvalidPayload("payload too large")
            payload = json.loads(payload)
        else:
            if len(json.dumps(payload, allow_nan=False)) > 32768:
                raise InvalidPayload("payload too large")
        if not isinstance(payload, dict) or set(payload) - {"audio_cue", "period", "render"}:
            raise InvalidPayload("invalid scene envelope")
        commands = payload.get("render")
        if not isinstance(commands, list) or len(commands) > MAX_COMMANDS:
            raise InvalidPayload("invalid command list")
        cue = bounded_text(payload.get("audio_cue", ""), 400)
        period = payload.get("period", "explore")
        if period not in ("introduction", "association", "recall", "explore"):
            raise InvalidPayload("invalid lesson period")
        scene = Scene(audio_cue=cue, period=period)
        objects = set()
        for index, raw in sorted(enumerate(commands), key=lambda pair: pair[1].get("start_ms", 0) if isinstance(pair[1], dict) and isinstance(pair[1].get("start_ms", 0), (int, float)) else 0):
            try:
                command = validate_command(raw)
                kind, identifier = command["primitive"], command.get("id")
                if kind in DRAW:
                    if identifier in objects or len(objects) >= MAX_OBJECTS:
                        raise InvalidPayload("duplicate id or too many objects")
                    objects.add(identifier)
                if kind in TRANSFORM and identifier not in objects:
                    raise InvalidPayload("animation refers to unknown object")
                if kind == "clear":
                    objects.clear()
                scene.commands.append(command)
            except InvalidPayload as error:
                scene.rejected.append(f"command {index}: {error}")
            except (TypeError, ValueError):
                scene.rejected.append(f"command {index} rejected")
        return scene
    except (ValueError, TypeError, RecursionError, OverflowError):
        return Scene(rejected=["invalid scene payload"])


def tool_declaration():
    props = {"primitive": {"type": "string", "enum": PRIMITIVES},
             "id": {"type": "string"}, "color": {"type": "string"}, "text": {"type": "string", "maxLength": 4},
             "closed": {"type": "boolean"}, "fill": {"type": "boolean"},
             "points": {"type": "array", "maxItems": MAX_POINTS, "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}},
             "wind": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}}
    for name in ("start_ms", "duration_ms", "x", "y", "cx", "cy", "radius", "w", "h", "width", "move_x", "move_y", "angle_deg", "factor", "turns", "speed", "amplitude", "cycles", "randomness"):
        props[name] = {"type": "number"}
    props["count"] = {"type": "integer", "minimum": 1, "maximum": MAX_PARTICLES}
    return {"name": "vector_canvas", "description": "Draw one minimal concept using bounded, timed 2D primitives when show_visual has no suitable picture. Speech need not wait for this tool. Coordinates are 640x480; paths have at most 15 points.",
            "parameters_json_schema": {"type": "object", "required": ["render"], "additionalProperties": False,
                "properties": {"audio_cue": {"type": "string", "maxLength": 400},
                    "period": {"type": "string", "enum": ["introduction", "association", "recall", "explore"]},
                    "render": {"type": "array", "maxItems": MAX_COMMANDS, "items": {"type": "object", "required": ["primitive"], "additionalProperties": False, "properties": props}}}}}
