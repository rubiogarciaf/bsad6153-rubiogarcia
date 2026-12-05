"""Actual-login source checks; deny-write probes always roll back. No model calls."""
from pathlib import Path
import sys

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.agent import connection, validate_evidence, EvidenceError
from app.riot_source_tools import get_balance_sources


def main():
    load_dotenv(ROOT / '.env', interpolate=False, encoding='utf-8-sig')
    rows = get_balance_sources(term='Annie', limit=20)
    if not rows:
        raise RuntimeError('No validated source documents')
    print('PASS: app_reader source retrieval; documents:', len(rows))
    print('Freshly checked:', sum(r['recently_verified'] for r in rows))
    print('Patch-note documents:', sum(r['kind'] == 'patch_notes' for r in rows))
    print('Reference versions:', sorted({r['version'] for r in rows if r['kind'] == 'champions'}))
    print('Public patch labels:', sorted({r['version'] for r in rows if r['kind'] == 'patch_notes'}))
    if not any(r['kind'] == 'patch_notes' and 'Annie' in r['excerpt'] for r in rows):
        raise RuntimeError('Expected champion patch-note excerpt unavailable')
    for role in ('app_reader', 'agent_writer'):
        with connection(role) as conn:
            for table in ('riot_documents', 'riot_source_checks'):
                conn.execute('begin')
                try:
                    column = 'version' if table == 'riot_documents' else 'error_code'
                    conn.execute(f'update public.{table} set {column}={column} where false')
                except Exception as exc:
                    if getattr(exc, 'sqlstate', None) != '42501':
                        raise
                    print('PASS:', role, 'cannot update', table, '[42501]')
                else:
                    raise RuntimeError('Unexpected source write permission')
                finally:
                    conn.rollback()
            conn.execute('set transaction isolation level repeatable read')
            validate_evidence(conn, 'Stored Riot evidence probe', {'record_ids': {'riot_documents': [rows[0]['document_id']]}})
            try:
                validate_evidence(conn, 'Fabricated source evidence probe', {'record_ids': {'riot_documents': [9223372036854775807]}})
            except EvidenceError:
                print('PASS:', role, 'valid source ID accepted; fabricated source ID rejected')
            else:
                raise RuntimeError('Fabricated source evidence accepted')
            conn.rollback()
    print('PASS: source reader, evidence checks and write denials; every probe rolled back')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'FAIL: {type(exc).__name__}; connection details withheld')
        sys.exit(1)
