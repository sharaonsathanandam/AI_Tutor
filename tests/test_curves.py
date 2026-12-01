import copy
import unittest

from tutor.drawing_guide import validate_plan
from tutor.engine import Engine
from tutor.protocol import parse_scene


CURVE = {'primitive': 'draw_curve', 'id': 'wing',
         'points': [[320, 215], [150, 90], [120, 260], [320, 260]]}


class CurveTests(unittest.TestCase):
    def test_curve_is_smooth_and_stays_within_control_bounds(self):
        scene = parse_scene({'render': [CURVE]})
        self.assertFalse(scene.rejected)
        engine = Engine()
        engine.load(scene)
        points = engine.frame(0).shapes['wing'].points
        self.assertEqual(len(points), 65)
        self.assertEqual(points[0], (320, 215))
        self.assertEqual(points[-1], (320, 260))
        self.assertNotIn((150, 90), points)  # Controls are not polygon corners.
        self.assertTrue(all(120 <= x <= 320 and 90 <= y <= 260 for x, y in points))
        self.assertTrue(all(abs(b[0]-a[0]) < 10 and abs(b[1]-a[1]) < 10 for a, b in zip(points, points[1:])))

    def test_curve_validation_rejects_bad_controls_and_lesson_bounds(self):
        for points in ([[100, 100], [200, 200]], [[100, 100]]*5,
                       [[-1, 100]]*4, [[float('nan'), 100]]*4):
            self.assertTrue(parse_scene({'render': [dict(CURVE, points=points)]}).rejected)
        plan = {'steps': [{'instruction': 'Draw a curve.', 'additions': [CURVE]},
                          {'instruction': 'Draw a sleeping line.', 'additions': [
                              {'primitive': 'draw_line', 'id': 'base', 'points': [[320, 260], [340, 260]]}]}]}
        validate_plan(plan)
        outside = copy.deepcopy(plan)
        outside['steps'][0]['additions'][0]['points'][1][0] = 20
        with self.assertRaises(ValueError): validate_plan(outside)

    def test_partial_curve_reveal_and_straight_paths_remain_distinct(self):
        engine = Engine()
        engine.load(parse_scene({'render': [dict(CURVE, duration_ms=1000)]}))
        middle = engine.frame(500).shapes['wing'].points
        self.assertEqual(len(middle), 34)
        self.assertAlmostEqual(middle[-1][0], 181.25)
        engine.load(parse_scene({'render': [dict(CURVE, primitive='draw_path')]}))
        self.assertEqual(len(engine.frame(0).shapes['wing'].points), 4)
