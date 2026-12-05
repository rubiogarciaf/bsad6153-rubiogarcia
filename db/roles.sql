-- Password-free application and agent roles. Run as the configured owner after
-- schema.sql (or its marked AGENT TABLES block on an existing database).
-- Set passwords privately in the SQL editor, never here. Use APP_DATABASE_URL
-- for app_reader and AGENT_DATABASE_URL for agent_writer.
begin;

do $$
declare
    role_name text;
    relation record;
    column_list text;
begin
    foreach role_name in array array['app_reader', 'agent_writer'] loop
        if not exists (select 1 from pg_roles where rolname = role_name) then
            execute format('create role %I login nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls', role_name);
        end if;
        -- Refuse elevated roles, memberships, or ownership rather than silently
        -- reusing them or removing unrelated privileges.
        if exists (select 1 from pg_roles where rolname = role_name
            and (rolsuper or rolcreatedb or rolcreaterole or rolreplication or rolbypassrls))
        or exists (select 1 from pg_auth_members where member = role_name::regrole)
        or exists (select 1 from pg_class where relowner = role_name::regrole)
        or exists (select 1 from pg_namespace where nspowner = role_name::regrole) then
            raise exception 'Unexpected elevated role, membership, or ownership for %', role_name;
        end if;
        execute format('alter role %I login noinherit', role_name);
        execute format('revoke all privileges on schema public from %I', role_name);
        -- Table revokes alone do not remove previous column-level grants.
        for relation in
            select c.oid, c.relname from pg_class c
            join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm', 'f')
              and c.relname in ('players', 'champions', 'ladder_snapshots',
                  'matches', 'participants', 'sync_runs', 'agent_runs', 'agent_proposals',
                  'riot_documents', 'riot_source_checks', 'agent_requests')
        loop
            execute format('revoke all privileges on table public.%I from %I', relation.relname, role_name);
            select string_agg(format('%I', attname), ', ' order by attnum)
                into column_list from pg_attribute
                where attrelid = relation.oid and attnum > 0 and not attisdropped;
            execute format('revoke all privileges (%s) on table public.%I from %I',
                column_list, relation.relname, role_name);
        end loop;
    end loop;
end $$;

grant usage on schema public to app_reader, agent_writer;
grant select on table public.players, public.champions, public.ladder_snapshots,
    public.matches, public.participants, public.agent_runs, public.agent_proposals
    to app_reader, agent_writer;
grant insert, update on public.agent_runs to agent_writer;
grant insert (run_id, content, evidence) on public.agent_proposals to agent_writer;
grant update (status, reviewed_at, reviewer_note) on public.agent_proposals to app_reader;

-- This project stores sync reports in Actions artifacts, so sync_runs is absent.
-- If a deployment has that table, grant its read access explicitly. Re-run this
-- file after adding it; no blanket/default grants on future tables are used.
do $$
begin
    if to_regclass('public.agent_requests') is not null then
        grant select on public.agent_requests to app_reader, agent_writer;
        grant insert (request_key,settings) on public.agent_requests to app_reader;
        grant update (status,claimed_at,finished_at,run_id,failure_reason) on public.agent_requests to agent_writer;
    end if;
    if to_regclass('public.riot_documents') is not null then
        grant select on public.riot_documents to app_reader, agent_writer;
    end if;
    if to_regclass('public.riot_source_checks') is not null then
        grant select on public.riot_source_checks to app_reader, agent_writer;
    end if;
    if to_regclass('public.sync_runs') is not null then
        grant select on public.sync_runs to agent_writer;
    else
        raise notice 'public.sync_runs is absent; sync history remains in Actions artifacts';
    end if;
end $$;

-- Check effective privileges, including PUBLIC grants. Allow only the specified
-- writes. A broad UPDATE on proposals must fail even for the reviewer.
do $$
declare
    role_name text;
    relation record;
    col record;
    permission text;
    allowed boolean;
begin
    foreach role_name in array array['app_reader', 'agent_writer'] loop
        if has_schema_privilege(role_name, 'public', 'CREATE') then
            raise exception 'Unexpected effective schema CREATE for %', role_name;
        end if;
        for relation in
            select c.oid, c.relname from pg_class c
            join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm', 'f')
        loop
            foreach permission in array array['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'] loop
                allowed := role_name = 'agent_writer' and relation.relname = 'agent_runs'
                    and permission in ('INSERT', 'UPDATE');
                if not allowed and has_table_privilege(role_name, relation.oid, permission) then
                    raise exception 'Unexpected effective % on % for %', permission, relation.relname, role_name;
                end if;
            end loop;
            for col in select attnum, attname from pg_attribute
                where attrelid = relation.oid and attnum > 0 and not attisdropped
            loop
                foreach permission in array array['INSERT', 'UPDATE', 'REFERENCES'] loop
                    allowed := (role_name = 'agent_writer' and relation.relname = 'agent_runs'
                            and permission in ('INSERT', 'UPDATE'))
                        or (role_name = 'agent_writer' and relation.relname = 'agent_proposals'
                            and permission = 'INSERT' and col.attname in ('run_id', 'content', 'evidence'))
                        or (role_name = 'app_reader' and relation.relname = 'agent_proposals'
                            and permission = 'UPDATE' and col.attname in ('status', 'reviewed_at', 'reviewer_note'))
                        or (role_name = 'app_reader' and relation.relname = 'agent_requests'
                            and permission = 'INSERT' and col.attname in ('request_key','settings'))
                        or (role_name = 'agent_writer' and relation.relname = 'agent_requests'
                            and permission = 'UPDATE' and col.attname in ('status','claimed_at','finished_at','run_id','failure_reason'));
                    if not allowed and has_column_privilege(role_name, relation.oid, col.attnum, permission) then
                        raise exception 'Unexpected effective % on %.% for %', permission, relation.relname, col.attname, role_name;
                    end if;
                end loop;
            end loop;
        end loop;
    end loop;
end $$;
-- Identity inserts need no sequence grants. New tables need reviewed grants.
commit;
