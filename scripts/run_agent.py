"""GitHub Actions entry point. No desktop or web-server agent execution."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.agent import run_agent, Store
from app.agent_queue import claim, finish, fail_active, validate_settings


def main():
    if os.getenv('GITHUB_ACTIONS') != 'true':
        raise RuntimeError('Agent execution is available only through GitHub Actions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cleanup', action='store_true')
    args = parser.parse_args()
    if args.cleanup:
        fail_active()
        return 0
    target = os.getenv('AGENT_REQUEST_ID', '').strip()
    if target and (not target.isascii() or not target.isdigit() or not 0 < int(target) < 9223372036854775808):
        raise ValueError('Invalid request ID')
    request = claim(int(target) if target else None)
    if not request:
        print('No queued request; no model calls made.')
        return 0
    try:
        validate_settings(request['settings'])
        run = run_agent(request['settings'], store=Store(request['request_id']),
            progress=lambda r: print(json.dumps({'run_id':r['run_id'],'status':r['status'],
                'steps':len([s for s in r['steps'] if 'step' in s]),'cost_usd':r['cost_usd']}), flush=True))
        status = 'failed' if run['status']=='failed' else 'completed'
        finish(request['request_id'], status, 'See saved run trace' if status=='failed' else None)
        print(json.dumps({'request_id':request['request_id'],'run_id':run['run_id'],'status':run['status']}))
        return int(status=='failed')
    except Exception:
        finish(request['request_id'],'failed','Agent configuration or execution failed; see GitHub run')
        raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("Agent unavailable; check private configuration. Details withheld.")
        sys.exit(1)
