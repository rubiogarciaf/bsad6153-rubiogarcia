"""Prepare password-free grants or verify a real app login, with forced rollbacks.

  python scripts/check_reader.py --prepare-role
  python scripts/check_reader.py
No SET ROLE impersonation is used as proof of an app login.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid
import psycopg
from psycopg.conninfo import conninfo_to_dict
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
TABLES = ('players','champions','ladder_snapshots','matches','participants')

def privileges(conn):
    cur = conn.execute("""select c.relname as table_name,
      has_table_privilege('app_reader',c.oid,'SELECT') as can_select,
      has_table_privilege('app_reader',c.oid,'INSERT') as can_insert,
      has_table_privilege('app_reader',c.oid,'UPDATE') as can_update,
      has_table_privilege('app_reader',c.oid,'DELETE') as can_delete,
      has_table_privilege('app_reader',c.oid,'TRUNCATE') as can_truncate,
      has_table_privilege('app_reader',c.oid,'REFERENCES,TRIGGER') as other_table_rights,
      (has_any_column_privilege('app_reader',c.oid,'REFERENCES')
       or exists(select 1 from pg_attribute a
         where a.attrelid=c.oid and a.attnum>0 and not a.attisdropped
         and has_column_privilege('app_reader',c.oid,a.attnum,'INSERT')
         and not (c.relname='agent_requests' and a.attname in ('request_key','settings')))
       or exists(select 1 from pg_attribute a
         where a.attrelid=c.oid and a.attnum>0 and not a.attisdropped
         and has_column_privilege('app_reader',c.oid,a.attnum,'UPDATE')
         and not (c.relname='agent_proposals'
           and a.attname in ('status','reviewed_at','reviewer_note')))) as unexpected_column_write
      from pg_class c join pg_namespace n on n.oid=c.relnamespace
      where n.nspname='public' and c.relkind in ('r','p','v','m','f') order by c.relname""")
    names = [c.name for c in cur.description]
    return [dict(zip(names,r)) for r in cur.fetchall()]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-role',action='store_true')
    parser.add_argument('--diagnose',action='store_true',help='Connection-only checks; fixed labels, never connection details')
    parser.add_argument('--role-status',action='store_true',help='Owner-side booleans for reader credential presence/expiry; no hashes')
    args = parser.parse_args()
    load_dotenv(ROOT/'.env')
    result = {'measured_at_utc':datetime.now(timezone.utc).isoformat()}
    if args.role_status:
        with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=15) as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            cur = conn.execute("""select rolcanlogin as can_login,
                coalesce(rolvaliduntil<now(),false) as expired,
                rolpassword is not null as password_is_set,
                coalesce(rolpassword like 'SCRAM-SHA-256$%',false) as password_has_scram_format
                from pg_authid where rolname='app_reader'""")
            result.update(dict(zip([c.name for c in cur.description],cur.fetchone())))
        (ROOT/'docs/reader_connection_status.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(result,indent=2))
        return 0
    if args.diagnose:
        params = conninfo_to_dict(os.environ['APP_DATABASE_URL'])
        user = params.get('user','')
        print(json.dumps({'username_is_app_reader_with_project_suffix':user.startswith('app_reader.'),
            'username_is_owner':user.startswith('postgres'),
            'pooler_host':params.get('host','').endswith('.pooler.supabase.com'),
            'session_port':params.get('port')=='5432',
            'password_present':bool(params.get('password'))}))
        with psycopg.connect(os.environ['APP_DATABASE_URL'],connect_timeout=10) as conn:
            session,current = conn.execute('select session_user,current_user').fetchone()
            print(json.dumps({'actual_session_is_app_reader':session=='app_reader',
                              'actual_current_is_app_reader':current=='app_reader'}))
        return 0
    if args.prepare_role:
        with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=15,autocommit=True) as conn:
            conn.execute((ROOT/'db/roles.sql').read_text(),prepare=False)
            result.update(status='role_prepared',evidence_type='owner catalog inspection; not app login proof',
                          privileges=privileges(conn))
        name = 'role_setup_results.json'
    else:
        if not os.getenv('APP_DATABASE_URL'):
            print(json.dumps({'status':'pending','reason':'Configure APP_DATABASE_URL privately; do not paste it into chat.'}))
            return 2
        result['tests'] = []
        with psycopg.connect(os.environ['APP_DATABASE_URL'],connect_timeout=15,autocommit=True) as conn:
            conn.execute("SET statement_timeout='15s'")
            conn.execute("SET lock_timeout='3s'")
            session, current = conn.execute('select session_user,current_user').fetchone()
            result['identity'] = {'session_user':session,'current_user':current}
            # A private misconfigured admin URL must never trigger write tests.
            if session != 'app_reader' or current != 'app_reader':
                raise ValueError('Expected actual app_reader login; stopped before write tests')
            result['role_attributes'] = dict(zip(
                ('login','superuser','createdb','createrole','replication','bypassrls'),
                conn.execute("select rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls from pg_roles where rolname=current_user").fetchone()))
            result['membership_count'] = conn.execute('select count(*) from pg_auth_members where member=current_user::regrole').fetchone()[0]
            result['can_create_public'] = conn.execute("select has_schema_privilege(current_user,'public','CREATE')").fetchone()[0]
            result['privileges'] = privileges(conn)
            result['select_sql'] = 'select count(*) from public.matches'
            result['selected_matches'] = conn.execute(result['select_sql']).fetchone()[0]
            # Each statement has its own explicit transaction, with unconditional rollback.
            # DELETE targets a real row but executes zero rows, avoiding any cascade/trigger effect.
            tests = [
                ('INSERT','insert into public.players (puuid) values (%s)',('m2_permission_probe_'+uuid.uuid4().hex,)),
                ('DELETE','delete from public.matches where match_id=(select min(match_id) from public.matches) and false',())]
            for label, statement, params in tests:
                entry = {'operation':label,'sql':statement,'transaction':'separate BEGIN; always ROLLBACK'}
                conn.execute('BEGIN')
                try:
                    conn.execute('SET TRANSACTION READ WRITE')
                    conn.execute(statement,params)
                    entry['outcome'] = 'UNEXPECTED SUCCESS'
                except psycopg.Error as exc:
                    entry.update(outcome='permission denied' if exc.sqlstate=='42501' else 'unexpected failure', sqlstate=exc.sqlstate)
                finally:
                    conn.execute('ROLLBACK')
                    entry['rolled_back'] = True
                result['tests'].append(entry)
                if entry['outcome'] != 'permission denied':
                    result['status'] = 'STOP: fix unexpected access or failure before proceeding'
                    break
            elevated = any(result['role_attributes'][k] for k in ('superuser','createdb','createrole','replication','bypassrls'))
            writes = any(any(v for k,v in r.items() if k not in ('table_name','can_select')) for r in result['privileges'])
            selects = {r['table_name'] for r in result['privileges'] if r['can_select']}
            passed = (not elevated and not writes and not result['membership_count']
                and not result['can_create_public'] and set(TABLES).issubset(selects)
                and result['selected_matches']>=500 and len(result['tests'])==2
                and all(t['outcome']=='permission denied' for t in result['tests']))
            result['status'] = 'passed' if passed else 'STOP: fix privileges before proceeding'
        name = 'reader_results.json'
    (ROOT/'docs'/name).write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))
    return 0 if args.prepare_role or result['status']=='passed' else 1

if __name__=='__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Inspect exception text only to produce fixed diagnostic labels. Never echo it.
        message = str(exc).lower()
        categories = [label for label,needle in (
            ('password authentication failed','password authentication failed'),
            ('tenant or user not found','tenant or user not found'),
            ('invalid user or password','invalid user or password'),
            ('invalid password','invalid password'),
            ('invalid credentials','invalid credentials'),
            ('unsupported or invalid secret format','unsupported or invalid secret format'),
            ('project reference error','project'),('tenant error','tenant'),
            ('signature error','signature'),('token error','token'),
            ('authentication error','authentication'),
            ('password-related error','password'),
            ('SASL negotiation','sasl'),('SCRAM negotiation','scram'),
            ('name resolution failure','translate host'),('timeout','timeout'),
            ('SSL','ssl'),('URI encoding','percent-encoded'),
            ('provider reported invalid input','invalid')) if needle in message]
        print(json.dumps({'status':'failed','error_type':type(exc).__name__,
                          'sqlstate':getattr(exc,'sqlstate',None),'diagnostic_categories':categories}))
        raise SystemExit(1)
