"""Final GitHub-only health/state verification. No model calls or review decisions."""
import os
from pathlib import Path
import sys
from urllib.request import urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.agent import history, connection
from app.agent_queue import requests
from app.agent_display import readable_run


def main():
    if os.getenv('GITHUB_ACTIONS') != 'true':
        raise RuntimeError('Verification is available only through GitHub Actions')
    with urlopen('https://league-lens.onrender.com/_stcore/health',timeout=90) as response:
        if response.status != 200 or response.read(100).strip() != b'ok':
            raise RuntimeError('Unexpected app health response')
    print('PASS: deployed Streamlit health endpoint returned HTTP 200 / ok')
    runs, proposals = history()
    queued = requests()
    completed = next((q for q in queued if q['status']=='completed' and q['run_id']),None)
    if not completed:
        raise RuntimeError('No completed hosted request')
    run = next(r for r in runs if r['run_id']==completed['run_id'])
    count = len([s for s in run['steps'] if 'step' in s])
    if run['status'] != 'completed' or count > readable_run(run)['max_steps'] or run['cost_usd'] > 1:
        raise RuntimeError('Unexpected completed trace or budget')
    print(f"PASS: app_reader sees completed request {completed['request_id']} / run {run['run_id']}: {count} calls, ${run['cost_usd']}")
    print(f'Visible saved proposals: {len(proposals)}; no review decisions were made')
    for role,sql in [
        ('app_reader',"update public.agent_requests set status='completed',finished_at=now() where false"),
        ('agent_writer',"update public.agent_requests set settings='{}'::jsonb where false")]:
        with connection(role) as conn:
            try:
                conn.execute(sql)
            except Exception as exc:
                if getattr(exc,'sqlstate',None) != '42501':
                    raise
                print(f'PASS: {role} forbidden queue write denied [42501]')
            else:
                raise RuntimeError('Unexpected queue permission')
            finally:
                conn.rollback()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('Hosted verification failed; private details withheld')
