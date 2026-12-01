-- Vercel mode, phase 4: events and kv are private service tables.
-- Run with: supabase db query --linked --file supabase/tests/events_kv_migrations.sql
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


select pg_temp.check_result('events and kv exist with RLS and no policies',
  (select count(*) = 2 and bool_and(c.relrowsecurity) from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'raphael_core' and c.relname in ('events', 'kv'))
  and (select count(*) = 0 from pg_policies where schemaname = 'raphael_core' and tablename in ('events', 'kv')));

select pg_temp.check_result('anon and authenticated cannot touch events or kv',
  (select bool_and(not has_table_privilege(r, t, p))
   from unnest(array['anon', 'authenticated']) as r,
        unnest(array['raphael_core.events', 'raphael_core.kv']) as t,
        unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE']) as p));

-- Behavior: streams keep insertion order and containment filters work.
insert into raphael_core.events (stream, payload) values
  ('qualification', '{"n": 1, "action_id": "a"}'), ('qualification', '{"n": 2, "action_id": "b"}'),
  ('other', '{"n": 3, "action_id": "a"}');
select pg_temp.check_result('events filter by stream and containment in order',
  (select array_agg((payload ->> 'n')::int order by id) = array[1] from raphael_core.events
   where stream = 'qualification' and payload @> '{"action_id": "a"}'));

insert into raphael_core.kv (namespace, key, value) values ('qualification', 'k', '{"v": 1}');
select pg_temp.check_result('kv primary key is namespace plus key',
  (select count(*) = 1 from raphael_core.kv where namespace = 'qualification' and key = 'k'));

select name from qualification_results order by name;
rollback;
