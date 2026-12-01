"""Subject-independent feedback from actual rendered geometry for AI plan review."""
import math
from .engine import Engine
from .protocol import Scene


def review_geometry(plan):
    engine = Engine()
    commands = [c for step in plan['steps'] for c in step['additions']]
    engine.load(Scene(commands=commands))
    shapes = engine.frame(0).shapes
    report = []
    for command in commands:
        identifier = command['id']
        shape = shapes[identifier]
        xs, ys = zip(*shape.points)
        item = {'id': identifier, 'primitive': command['primitive'],
                'bounds': [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)],
                'width': round(max(xs)-min(xs), 1), 'height': round(max(ys)-min(ys), 1)}
        if command['primitive'] in ('draw_curve', 'draw_line', 'draw_path'):
            item['endpoints'] = [list(shape.points[0]), list(shape.points[-1])]
            gaps = []
            for endpoint in (shape.points[0], shape.points[-1]):
                distances = [(min(math.dist(endpoint, p) for p in other.points), key)
                             for key, other in shapes.items() if key != identifier]
                if distances:
                    distance, key = min(distances)
                    gaps.append({'nearest_stroke': key, 'gap_pixels': round(distance, 1)})
            item['endpoint_connections'] = gaps
        report.append(item)
    return report
