"""Opt-in local model evaluation. Fixtures are test data, never runtime templates."""
import json
import argparse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tutor.drawing_guide import validate_plan
from tutor.drawing_vision import VisionReviewer, render_images


def fixture(bad=False):
    def curve(identifier, points):
        return {'primitive': 'draw_curve', 'id': identifier, 'points': points}
    def line(identifier, points):
        return {'primitive': 'draw_line', 'id': identifier, 'points': points}
    if bad:
        parts = [
            ('Draw a standing line for the body.', [line('body', [[320,190],[320,290]])]),
            ('Draw two large curved upper wings.', [curve('ul', [[320,190],[310,150],[200,150],[320,100]]), curve('ur', [[320,190],[330,150],[440,150],[320,100]])]),
            ('Draw two smaller curved lower wings.', [curve('ll', [[320,240],[310,270],[220,270],[320,240]]), curve('lr', [[320,240],[330,270],[420,270],[320,240]])]),
            ('Add two slanting feelers.', [line('al', [[320,190],[310,170]]), line('ar', [[320,190],[330,170]])])]
    else:
        parts = [
            ('Draw a small circle for the head.', [{'primitive':'draw_circle','id':'head','x':320,'y':180,'radius':15}]),
            ('Draw a standing line down from the head for the body.', [line('body', [[320,195],[320,310]])]),
            ('Add one big curved upper wing on each side.', [curve('ul', [[320,215],[150,90],[120,260],[320,260]]), curve('ur', [[320,215],[490,90],[520,260],[320,260]])]),
            ('Add two smaller curved wings below.', [curve('ll', [[320,260],[155,240],[190,380],[320,300]]), curve('lr', [[320,260],[485,240],[450,380],[320,300]])]),
            ('Add two slanting feelers from the head.', [line('al', [[310,165],[290,140]]), line('ar', [[330,165],[350,140]])])]
    return validate_plan({'steps': [{'instruction': instruction, 'additions': strokes} for instruction, strokes in parts]})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', choices=['malformed', 'rounded'])
    args = parser.parse_args()
    reviewer = VisionReviewer()
    for name, bad in [('malformed', True), ('rounded', False)]:
        if args.fixture and args.fixture != name:
            continue
        plan = fixture(bad)
        final, steps = render_images(plan)
        Path(f'/tmp/vision-{name}.png').write_bytes(final)
        Path(f'/tmp/vision-{name}-steps.png').write_bytes(steps)
        try:
            result = reviewer.review('butterfly', plan)
        except Exception as error:
            result = {'error': str(error)}
        print(json.dumps({'fixture': name, 'result': result}), flush=True)
