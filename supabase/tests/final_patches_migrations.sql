-- Vercel mode, phase 3b: final patches are private ciphertext rows.
-- Run with: supabase db query --linked --file supabase/tests/final_patches_migrations.sql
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

select pg_temp.check_result('final_patches exists with RLS and no policies',
  (select c.relrowsecurity from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = 'raphael_core' and c.relname = 'final_patches')
  and (select count(*) = 0 from pg_policies where schemaname = 'raphael_core' and tablename = 'final_patches'));

select pg_temp.check_result('anon and authenticated cannot read final_patches',
  (not has_table_privilege('anon', 'raphael_core.final_patches', 'SELECT'))
  and (not has_table_privilege('authenticated', 'raphael_core.final_patches', 'SELECT')));

select pg_temp.check_result('final_patches has no plaintext column',
  (select count(*) = 0 from information_schema.columns
   where table_schema = 'raphael_core' and table_name = 'final_patches'
     and (column_name in ('content', 'files', 'patch', 'plaintext') or data_type in ('json', 'jsonb', 'text') and column_name not in ('run_id', 'key_id', 'digest'))));

-- Behavior: a well-formed ciphertext row round-trips; malformed rows are refused.
insert into raphael_core.final_patches (run_id, key_id, nonce, ciphertext, digest)
values ('qualification-run', repeat('a', 16), decode(repeat('00', 12), 'hex'), decode(repeat('ff', 40), 'hex'), repeat('b', 64));
select pg_temp.check_result('ciphertext round-trips as bytes',
  (select octet_length(ciphertext) = 40 from raphael_core.final_patches where run_id = 'qualification-run'));

create function pg_temp.rejects(statement text) returns boolean
language plpgsql as $$
begin
  execute statement;
  return false;
exception when check_violation then
  return true;
end;
$$;
select pg_temp.check_result('short nonces are refused',
  pg_temp.rejects($q$insert into raphael_core.final_patches (run_id, key_id, nonce, ciphertext, digest)
    values ('bad-nonce', repeat('a', 16), decode('00', 'hex'), decode(repeat('ff', 40), 'hex'), repeat('b', 64))$q$));

select name from qualification_results order by name;
rollback;
