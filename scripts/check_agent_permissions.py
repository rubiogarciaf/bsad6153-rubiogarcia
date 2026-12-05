"""Verify agent/app permissions using actual logins and rolled-back transactions.

Run from the repository root: .venv/Scripts/python.exe scripts/check_agent_permissions.py
Credentials are read privately from .env; no passwords or URLs are printed.
"""
import argparse
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def connect(key, expected):
    url = os.getenv(key, '').strip()
    if not url:
        raise RuntimeError(f'{key} is missing; configure it privately in .env')
    conn = psycopg.connect(url, connect_timeout=15, autocommit=True)
    identity = conn.execute('select session_user, current_user').fetchone()
    print(f'{key}: session_user={identity[0]}, current_user={identity[1]}')
    if identity != (expected, expected):
        conn.close()
        raise RuntimeError(f'{key} must authenticate directly as {expected}')
    return conn


def test(conn, label, statements, denied=False, verify=None):
    print(f'\n{label}\nBEGIN;')
    conn.execute('BEGIN')
    try:
        run_id = None
        for statement in statements:
            if run_id is not None:
                statement = statement.replace(':run_id', str(run_id))
            print(statement + ';')
            cursor = conn.execute(statement)
            if cursor.description:
                rows = cursor.fetchall()
                print(rows)
                if statement.startswith('INSERT INTO public.agent_runs'):
                    run_id = rows[0][0]
                elif verify:
                    verify(rows)
            else:
                print(cursor.statusmessage)
    except psycopg.Error as exc:
        print(f'ERROR [{exc.sqlstate}]: {exc.diag.message_primary}')
        if not denied or exc.sqlstate != '42501':
            raise
    else:
        if denied:
            raise AssertionError('Expected insufficient_privilege (42501)')
    finally:
        conn.execute('ROLLBACK')
        print('ROLLBACK;')


def check_pending(rows):
    assert len(rows) == 1 and rows[0][1] == 'pending', rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', choices=('all', 'agent_writer', 'app_reader'), default='all')
    args = parser.parse_args()
    load_dotenv(ROOT / '.env')
    # Every test owns its transaction, including each expected failure. Identity
    # sequences may advance despite rollback; no table rows persist.
    if args.role in ('all', 'agent_writer'):
        with connect('AGENT_DATABASE_URL', 'agent_writer') as agent:
            check_agent(agent)
    if args.role in ('all', 'app_reader'):
        with connect('APP_DATABASE_URL', 'app_reader') as reader:
            check_reviewer(reader)
    print('\nPASS: all requested permission checks matched; every test rolled back.')


def check_agent(agent):
    test(agent, 'Agent: DELETE on a data table is denied',
         ['DELETE FROM public.matches WHERE false'], denied=True)
    test(agent, 'Agent: approving a proposal is denied',
         ["UPDATE public.agent_proposals SET status = 'accepted' WHERE false"], denied=True)
    test(agent, 'Agent: inserting an accepted proposal is denied',
         ["INSERT INTO public.agent_proposals (run_id, content, evidence, status) "
          "VALUES (0, 'Permission probe', '{}'::jsonb, 'accepted')"], denied=True)
    for table in ('players', 'champions', 'ladder_snapshots', 'matches',
                  'participants', 'agent_runs', 'agent_proposals'):
        test(agent, f'Agent: SELECT on {table} succeeds',
             [f'SELECT count(*) >= 0 AS readable FROM public.{table}'])
    if agent.execute("SELECT to_regclass('public.sync_runs') IS NOT NULL").fetchone()[0]:
        test(agent, 'Agent: SELECT on sync_runs succeeds',
             ['SELECT count(*) >= 0 AS readable FROM public.sync_runs'])
    else:
        print('\nsync_runs: absent (sync reports are Actions artifacts); no SELECT test possible.')
    test(agent, 'Agent: run insert/update and pending proposal insert succeed', [
        "INSERT INTO public.agent_runs (goal) VALUES ('Permission probe') RETURNING run_id",
        "UPDATE public.agent_runs SET status = 'completed', finished_at = now(), "
        "steps = '[{\"tool\":\"permission_probe\"}]'::jsonb, tokens_in = 1, "
        "tokens_out = 1, cost_usd = 0 WHERE run_id = :run_id",
        "INSERT INTO public.agent_proposals (run_id, content, evidence) "
        "VALUES (:run_id, 'Permission probe', "
        "'{\"record_ids\":[],\"tool_calls\":[\"permission_probe\"]}'::jsonb) RETURNING proposal_id, status",
    ], verify=check_pending)


def check_reviewer(reader):
    test(reader, 'Reviewer: changing proposal content is denied',
         ["UPDATE public.agent_proposals SET content = 'Changed' WHERE false"], denied=True)
    test(reader, 'Reviewer: agent tables are readable', [
        'SELECT count(*) >= 0 AS readable FROM public.agent_runs',
        'SELECT count(*) >= 0 AS readable FROM public.agent_proposals',
    ])
    test(reader, 'Reviewer: review columns are writable', [
        "UPDATE public.agent_proposals SET status = 'accepted', reviewed_at = now(), "
        "reviewer_note = 'Permission probe' WHERE false",
    ])


if __name__ == '__main__':
    try:
        main()
    except psycopg.Error as exc:
        print(f'FAIL: {type(exc).__name__}, SQLSTATE={exc.sqlstate}; connection details withheld')
        raise SystemExit(1)
    except RuntimeError as exc:
        print(f'FAIL: {exc}')
        raise SystemExit(1)
