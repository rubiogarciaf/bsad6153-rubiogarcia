"""Explicit manual Actions smoke request; uses the app's real queue function."""
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.agent_queue import enqueue

if os.getenv('GITHUB_ACTIONS') != 'true':
    raise SystemExit('Smoke requests are available only through GitHub Actions')
request_id=enqueue(dict(rank_range='ALL',min_picks=30,win_change_pp=3,pick_change_pp=2))
print(f'Queued smoke request {request_id} through the same app_reader submission path')
