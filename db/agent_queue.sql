-- Additive queue for the signed-in app; applied by the GitHub setup job.
create table if not exists public.agent_requests (
    request_id bigint generated always as identity primary key,
    request_key uuid not null unique,
    settings jsonb not null check (jsonb_typeof(settings)='object'),
    status text not null default 'queued' check(status in ('queued','running','completed','failed')),
    requested_at timestamptz not null default now(),
    claimed_at timestamptz,
    finished_at timestamptz,
    run_id bigint references public.agent_runs(run_id),
    failure_reason text,
    check ((status in ('completed','failed')) = (finished_at is not null))
);
create unique index if not exists agent_requests_one_active_idx
    on public.agent_requests ((true)) where status in ('queued','running');
revoke all on public.agent_requests from public, app_reader, agent_writer;
grant select on public.agent_requests to app_reader, agent_writer;
grant insert (request_key,settings) on public.agent_requests to app_reader;
grant update (status,claimed_at,finished_at,run_id,failure_reason)
    on public.agent_requests to agent_writer;
