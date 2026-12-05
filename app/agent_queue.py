"""The web app queues requests; only GitHub Actions executes the agent."""
from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
import psycopg
from app.agent import connection


def validate_settings(settings):
    if not isinstance(settings, dict) or set(settings) != {'rank_range','min_picks','win_change_pp','pick_change_pp'}:
        raise ValueError('Unexpected run settings')
    if settings['rank_range'] not in ('ALL','MASTER','GRANDMASTER','CHALLENGER'):
        raise ValueError('Unknown rank range')
    for field, low, high in [('min_picks',1,1000),('win_change_pp',0,100),('pick_change_pp',0,100)]:
        value = settings[field]
        if type(value) is not int or not low <= value <= high:
            raise ValueError('Run setting outside allowed range')
    return settings


def enqueue(settings, request_key=None):
    validate_settings(settings)
    key = UUID(str(request_key)) if request_key else uuid4()
    try:
        with connection('app_reader') as conn:
            conn.execute('select pg_advisory_xact_lock(6153, 27)')
            old = conn.execute('select request_id from public.agent_requests where request_key=%s', (key,)).fetchone()
            if old:
                return old['request_id']
            active = conn.execute("select request_id from public.agent_requests where status in ('queued','running') limit 1").fetchone()
            if active:
                raise ValueError('An agent request is already queued or running. Refresh its progress first.')
            recent = conn.execute("select request_id from public.agent_requests where requested_at > now()-interval '5 minutes' limit 1").fetchone()
            if recent:
                raise ValueError('Wait five minutes between agent requests.')
            return conn.execute('''insert into public.agent_requests(request_key,settings)
                values (%s,%s) returning request_id''', (key,Jsonb(settings))).fetchone()['request_id']
    except psycopg.errors.UniqueViolation:
        raise ValueError('An agent request is already queued or running. Refresh its progress first.') from None


def requests():
    with connection('app_reader') as conn:
        conn.execute('set transaction read only')
        return conn.execute('select * from public.agent_requests order by request_id desc limit 10').fetchall()


def claim(request_id=None):
    if request_id is not None and (type(request_id) is not int or request_id <= 0):
        raise ValueError('Invalid request ID')
    with connection('agent_writer') as conn:
        stale = conn.execute("""update public.agent_requests set status='failed', finished_at=now(),
            failure_reason='GitHub runner expired without retry'
            where status='running' and claimed_at < now()-interval '25 minutes' returning run_id""").fetchall()
        for row in stale:
            if row['run_id']:
                conn.execute("""update public.agent_runs set status='failed',finished_at=now(),
                    steps=steps || %s where run_id=%s and status='running'""",
                    (Jsonb([{'event':'run_end','reason':'GitHub runner expired; no automatic retry'}]),row['run_id']))
        target = ' and request_id=%s' if request_id is not None else ''
        return conn.execute("""update public.agent_requests set status='running',claimed_at=now()
            where request_id=(select request_id from public.agent_requests where status='queued'
                """ + target + """ order by request_id for update skip locked limit 1)
            returning request_id,settings""", (request_id,) if request_id is not None else ()).fetchone()


def finish(request_id, status, reason=None):
    if status not in ('completed','failed'):
        raise ValueError('Invalid request outcome')
    with connection('agent_writer') as conn:
        conn.execute('''update public.agent_requests set status=%s,finished_at=now(),failure_reason=%s
            where request_id=%s and status='running' ''', (status,reason,request_id))


def fail_active():
    with connection('agent_writer') as conn:
        rows = conn.execute("""update public.agent_requests set status='failed',finished_at=now(),
            failure_reason='GitHub runner failed or was cancelled; no automatic retry'
            where status='running' returning run_id""").fetchall()
        for row in rows:
            if row['run_id']:
                conn.execute("""update public.agent_runs set status='failed',finished_at=now(),
                    steps=steps || %s where run_id=%s and status='running'""",
                    (Jsonb([{'event':'run_end','reason':'GitHub runner failed or was cancelled'}]),row['run_id']))
