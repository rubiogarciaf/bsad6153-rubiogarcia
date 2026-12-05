"""Apply only the request-queue addition, from the manual GitHub setup job."""
import os
from pathlib import Path
import psycopg

if os.getenv('GITHUB_ACTIONS') != 'true':
    raise SystemExit('Setup is available only through GitHub Actions')
try:
    with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=10,sslmode='require',
                         options='-c statement_timeout=15000 -c lock_timeout=3000') as conn:
        conn.execute((Path(__file__).resolve().parents[1]/'db/agent_queue.sql').read_text(),prepare=False)
        for role in ('app_reader','agent_writer'):
            row=conn.execute("""select has_table_privilege(%s,'public.agent_requests','SELECT'),
                has_table_privilege(%s,'public.agent_requests','INSERT,UPDATE,DELETE,TRUNCATE')""",(role,role)).fetchone()
            if row != (True,False):
                raise RuntimeError('Queue table-level privilege verification failed')
    print('PASS: request queue ready; grants limited to submission and worker status columns')
except Exception:
    raise SystemExit('Queue setup failed; database details withheld')
