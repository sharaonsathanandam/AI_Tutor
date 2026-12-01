"""Opt-in paid image review evaluation; reads the cached butterfly without modifying it."""
import argparse
import json
from pathlib import Path
import runpy
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tutor.drawing_guide import validate_plan
from tutor.drawing_store import DrawingStore
from tutor.drawing_vision import GeminiReviewer
from tutor.safety import LivePermission, read_api_key

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--allow-billable-api', action='store_true')
    parser.add_argument('--invalidate-rejected-cache', action='store_true',
                        help='Save the rejected cached review and invalidate that exact plan, preserving history')
    args = parser.parse_args()
    permission = LivePermission(True, args.allow_billable_api, 'gemini-3.8-flash', 120)
    permission.require()
    from google import genai
    client = genai.Client(api_key=read_api_key(permission, args.env_file))
    rejected = None
    try:
        fixture = runpy.run_path(str(Path(__file__).with_name('check-drawing-vision.py')))['fixture']
        reviewer = GeminiReviewer(client)
        for name, plan, expected in [('cached butterfly', DrawingStore().lookup('butterfly'), False),
                                     ('rounded fixture', fixture(False), True)]:
            if plan is None:
                raise RuntimeError('Cached butterfly not found')
            result = reviewer.review('butterfly', validate_plan(plan))
            print(json.dumps({'case': name, 'review': result}), flush=True)
            assert result['approved'] is expected, f'Unexpected judgment for {name}'
            if name == 'cached butterfly':
                rejected = (plan, result)
        if args.invalidate_rejected_cache:
            store = DrawingStore()
            store.save_review('butterfly', *rejected)
            store.invalidate('butterfly', rejected[0])
            print('REJECTED_CACHE_INVALIDATED', flush=True)
        print('CLOUD_REVIEW_CHECK_PASS', flush=True)
    finally:
        client.close()
