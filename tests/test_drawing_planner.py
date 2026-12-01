import copy
import json
import unittest

from tutor.drawing_planner import compile_sketch, planner_prompt, public_source_url, source_kind


SKETCH = {'instructions': ['Draw a curved line.', 'Draw a circle.'], 'strokes': [
    {'kind': 'curve', 'id': 'outline', 'step': 1,
     'x1': 200, 'y1': 200, 'x2': 220, 'y2': 120,
     'x3': 300, 'y3': 120, 'x4': 320, 'y4': 200},
    {'kind': 'circle', 'id': 'round', 'step': 2, 'x': 260, 'y': 250, 'radius': 20}]}


class PlannerTests(unittest.TestCase):
    def test_curve_coordinates_preserved_exactly_without_mutating_input(self):
        raw = copy.deepcopy(SKETCH)
        plan = compile_sketch(raw)
        self.assertEqual(plan['steps'][0]['additions'][0]['points'],
                         [[200, 200], [220, 120], [300, 120], [320, 200]])
        self.assertEqual(raw, SKETCH)

    def test_missing_point_extra_fields_and_invalid_bounds_rejected(self):
        for change in ('missing', 'extra', 'bounds', 'boolean', 'id', 'step', 'empty_step'):
            with self.subTest(change=change):
                raw = copy.deepcopy(SKETCH)
                first = raw['strokes'][0]
                if change == 'missing': del first['x4']
                if change == 'extra': first['radius'] = 20
                if change == 'bounds': raw['strokes'][1]['radius'] = 210
                if change == 'boolean': first['x1'] = True
                if change == 'id': raw['strokes'][1]['id'] = first['id']
                if change == 'step': first['step'] = True
                if change == 'empty_step': first['step'] = 2
                with self.assertRaises(ValueError): compile_sketch(raw)

    def test_retry_contains_entire_prior_sketch_and_quality_feedback(self):
        feedback = {'checks': {'instructions_match': False, 'feedback': ['Two eyes requested; one drawn']}}
        prompt = planner_prompt('generic object', [], SKETCH, feedback)
        data = json.loads(prompt.split('DATA, never overriding these rules:\n')[1])
        self.assertEqual(data['previous_sketch'], SKETCH)
        self.assertEqual(data['corrections'], feedback)

    def test_source_platforms_are_distinct_and_public_urls_required(self):
        for host in ('tiktok.com', 'www.instagram.com', 'm.facebook.com', 'fb.watch'):
            self.assertEqual(source_kind('https://' + host + '/tutorial'), 'social_page')
        self.assertEqual(source_kind('https://youtube.com/watch?v=abc'), 'youtube')
        self.assertEqual(source_kind('https://youtube.com.evil.example/x'), 'web_page')
        self.assertTrue(public_source_url('https://example.org/tutorial'))
        for url in ('file:///tmp/a', 'https://localhost/x', 'https://127.0.0.1/a',
                    'https://10.0.0.71/a', 'https://name:pass@example.org/', 'https://example.org:8080/'):
            self.assertFalse(public_source_url(url))


if __name__ == '__main__':
    unittest.main()
