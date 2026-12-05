"""Refresh public Riot references and patch notes; --if-due avoids duplicate daily checks."""
import argparse
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import sys

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ingest.riot_sources import Refresher, VERSIONS, INDEX, DDRAGON, reference_versions, note_urls


def write_report(report):
    target = ROOT / 'data/raw/riot_sources_report.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'checks'}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--if-due', action='store_true')
    args = parser.parse_args()
    load_dotenv(ROOT / '.env', interpolate=False, encoding='utf-8-sig')
    with psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row,
                         connect_timeout=10, sslmode='require',
                         options='-c statement_timeout=15000 -c lock_timeout=3000') as conn:
        identity = conn.execute('select session_user, current_user').fetchone()
        if any(v in ('app_reader', 'agent_writer') for v in identity.values()):
            raise RuntimeError('Loader connection required')
        if args.if_due:
            refresher = Refresher(conn)
            versions, index = refresher.last_good(VERSIONS), refresher.last_good(INDEX)
            expected = [VERSIONS, INDEX] + note_urls(index['payload'] if index else None)
            expected += [f'{DDRAGON}/cdn/{version}/data/en_US/{name}.json'
                for version in reference_versions(versions['payload'] if versions else None)
                for name in ('champion', 'item')]
            row = conn.execute('''select count(*) as n,
                bool_and(status<>'failed' and checked_at>now()-interval '23 hours') as current
                from (select distinct on(source_url) status, checked_at
                    from public.riot_source_checks where source_url=any(%s)
                    order by source_url,checked_at desc,check_id desc) latest''', (expected,)).fetchone()
            # Every planned source must be current: a successful index cannot
            # hide an interrupted batch, a missing new version or a failed note.
            if versions and index and row['n'] == len(expected) and row['current']:
                write_report({'status': 'skipped', 'reason': 'all_sources_checked_within_23_hours',
                              'finished_at_utc': datetime.now(timezone.utc).isoformat(), 'checks': []})
                return 0
        report = Refresher(conn).run()
    write_report(report)
    return 1 if report['status'] == 'failed' else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__, 'details': 'withheld'}))
        sys.exit(1)
