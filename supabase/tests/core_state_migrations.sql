-- Vercel mode, phase 2: raphael_core schema is private and complete.
-- Run with: supabase db query --linked --file supabase/tests/core_state_migrations.sql
begin;
set local statement_timeout = '15s';
create temporary table qualification_results (name text primary key, passed boolean);
create function pg_temp.check_result(label text, ok boolean) returns void
language plpgsql as $$
begin
  if ok is distinct from true then raise exception 'Qualification failed: %', label; end if;
  insert into qualification_results values (label, true);
end;
$$;

select pg_temp.check_result('all core tables exist',
  (select count(*) = 10 from pg_tables where schemaname = 'raphael_core' and tablename in
    ('runs','decisions','raw_events','tenants','tenant_repos','users','sessions',
     'session_access','oauth_states','connectors')));

select pg_temp.check_result('every core table has RLS enabled',
  (select bool_and(c.relrowsecurity) from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'raphael_core' and c.relkind = 'r'));

select pg_temp.check_result('core tables have no RLS policies',
  (select count(*) = 0 from pg_policies where schemaname = 'raphael_core'));

select pg_temp.check_result('anon and authenticated cannot use the schema',
  (not has_schema_privilege('anon', 'raphael_core', 'USAGE'))
  and (not has_schema_privilege('authenticated', 'raphael_core', 'USAGE')));

select pg_temp.check_result('anon and authenticated hold no table privileges',
  (select count(*) = 0 from information_schema.role_table_grants
   where table_schema = 'raphael_core' and grantee in ('anon', 'authenticated', 'PUBLIC')));

select pg_temp.check_result('github identifiers are 64-bit',
  (select bool_and(data_type = 'bigint') from information_schema.columns
   where table_schema = 'raphael_core'
     and column_name in ('github_account_id', 'installation_id', 'github_user_id', 'created_by')));

select pg_temp.check_result('connectors table has heartbeat columns',
  (select count(*) = 3 from information_schema.columns
   where table_schema = 'raphael_core' and table_name = 'connectors'
     and column_name in ('connector_version', 'contracts_version', 'last_poll_at')));

-- Behavior: an upsert-and-read round trip works for the service connection.
insert into raphael_core.runs (run_id, tenant_id, status, updated_at, payload)
values ('qualification-run', 't1', 'running', '2026-11-29T00:00:00Z', '{"run_id": "qualification-run"}');
select pg_temp.check_result('runs round-trip jsonb payload',
  (select payload ->> 'run_id' = 'qualification-run' from raphael_core.runs where run_id = 'qualification-run'));

select name from qualification_results order by name;
rollback;
