"""Opt-in paid image lesson test; saves evidence, never modifies lesson/progress DB."""
import argparse
import json
from pathlib import Path
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tutor.image_lessons import ImageLessonPipeline
from tutor.safety import LivePermission, read_api_key


def run(args):
    from google import genai
    permission = LivePermission(True, args.allow_billable_api, 'gemini-3.1-flash-lite-image', 300)
    permission.require()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {'object': args.object, 'events': [], 'database_modified': False}
    index = 0
    def save():
        (args.output/'report.json').write_text(json.dumps(report, indent=2))
    def evidence(kind, value):
        nonlocal index
        if kind == 'images':
            index += 1
            (args.output/f'candidate-{index}-original.png').write_bytes(value['original'])
            (args.output/f'candidate-{index}-steps.png').write_bytes(value['sheet'])
            for step, frame in enumerate(value['frames'], 1):
                (args.output/f'candidate-{index}-step-{step}.png').write_bytes(frame)
            value = {'candidate': index}
        report['events'].append({'kind': kind, 'value': value})
        save()
    class Store:
        def find_references(self, key): return []
        def save_reference_links(self, references):
            evidence('discovered_references', references)
    client = genai.Client(api_key=read_api_key(permission, args.env_file))
    started = time.monotonic()
    try:
        pipeline = ImageLessonPipeline(client, Store(), evidence=evidence)
        if args.research:
            deadline = time.monotonic()+pipeline.budget
            method = pipeline.research(args.object, ['Use a simple cumulative six-step lesson.'], deadline, lambda: False)
            frames, sheet = pipeline.generate(args.object, method, [], deadline, lambda: False)
            review = pipeline.review(args.object, frames, sheet, deadline, lambda: False)
            report['approved'] = review['approved']
            report['reference_method'] = method
        else:
            previous = json.loads(args.previous.read_text())['lesson'] if args.previous else None
            lesson = pipeline.prepare(args.object, lambda text: print(text, flush=True),
                preferences=args.preferences, previous=previous, fresh=bool(args.previous or args.preferences))
            report['approved'] = True
            report['lesson'] = lesson
    except Exception as error:
        report.update(approved=False, error_type=type(error).__name__, error=str(error))
    finally:
        report['total_seconds'] = round(time.monotonic()-started, 3)
        save()
        client.close()
        print('IMAGE_LESSON_RESULT '+json.dumps({key: report[key] for key in ('object','approved','total_seconds')}), flush=True)
    return 0 if report['approved'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-billable-api', action='store_true')
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--object', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--research', action='store_true', help='Exercise the actual grounded fallback path directly')
    parser.add_argument('--preferences', default='')
    parser.add_argument('--previous', type=Path)
    sys.exit(run(parser.parse_args()))
