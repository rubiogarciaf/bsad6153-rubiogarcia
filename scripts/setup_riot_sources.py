"""Add only the two Riot-source tables. Default rehearsal; --apply commits.

Never executes the fresh-database schema or changes passwords/business records.
"""
import argparse
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
import psycopg

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    load_dotenv(ROOT / '.env', interpolate=False, encoding='utf-8-sig')
    with psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=10, sslmode='require',
                         options='-c statement_timeout=15000 -c lock_timeout=3000') as conn:
        identity = conn.execute('select session_user, current_user').fetchone()
        if any(role in ('app_reader', 'agent_writer') for role in identity):
            raise RuntimeError('Schema owner connection required')
        existing = conn.execute("select to_regclass('public.riot_documents'), to_regclass('public.riot_source_checks')").fetchone()
        if any(existing):
            raise RuntimeError('Source tables already exist; no schema changes attempted')
        conn.execute((ROOT / 'db/riot_sources.sql').read_text(encoding='utf-8'), prepare=False)
        for role in ('app_reader', 'agent_writer'):
            for table in ('riot_documents', 'riot_source_checks'):
                permissions = conn.execute("""select has_table_privilege(%s,%s,'SELECT'),
                    has_table_privilege(%s,%s,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
                    has_any_column_privilege(%s,%s,'INSERT,UPDATE,REFERENCES')""",
                    (role, 'public.' + table) * 3).fetchone()
                if permissions != (True, False, False):
                    raise RuntimeError('Source role permissions failed verification')
        if args.apply:
            conn.commit()
            print('COMMIT: created two source tables; both app roles have SELECT only')
        else:
            conn.rollback()
            print('PASS: additive migration rehearsal; ROLLBACK, no tables persisted')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'FAIL: {type(exc).__name__}; schema/connection details withheld')
        sys.exit(1)
