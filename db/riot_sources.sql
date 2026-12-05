-- Additive, one-time migration. Do not rerun schema.sql on the live database.
-- Apply through scripts/setup_riot_sources.py; its default is a rolled-back rehearsal.
create table public.riot_documents (
    document_id bigint generated always as identity primary key,
    source_url text not null check (source_url ~ '^https://(ddragon\.leagueoflegends\.com|www\.leagueoflegends\.com)/'),
    kind text not null check (kind in ('versions', 'patch_index', 'champions', 'items', 'patch_notes')),
    version text not null,
    content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
    payload jsonb not null,
    fetched_at timestamptz not null default now(),
    etag text,
    last_modified text,
    unique(source_url, content_sha256)
);
create table public.riot_source_checks (
    check_id bigint generated always as identity primary key,
    source_url text not null,
    checked_at timestamptz not null default now(),
    status text not null check (status in ('changed', 'unchanged', 'failed')),
    document_id bigint references public.riot_documents(document_id),
    http_status integer,
    error_code text,
    check ((status='failed' and error_code is not null)
        or (status<>'failed' and document_id is not null and error_code is null))
);
create index riot_documents_source_time_idx on public.riot_documents(source_url, fetched_at desc, document_id desc);
create index riot_checks_source_time_idx on public.riot_source_checks(source_url, checked_at desc, check_id desc);
revoke all on public.riot_documents, public.riot_source_checks from public, app_reader, agent_writer;
grant select on public.riot_documents, public.riot_source_checks to app_reader, agent_writer;
