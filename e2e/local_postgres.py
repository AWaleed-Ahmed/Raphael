"""Throwaway local Postgres for Vercel-mode tests when the Supabase CLI (Docker) is unavailable.

CI uses ``supabase db start`` (the real Supabase image). This helper is the local
fallback: it starts an embedded PostgreSQL (``pip install pgserver``), stubs the
Supabase pieces the migrations reference (the anon/authenticated/service_role roles
and ``auth.jwt()``), applies every ``supabase/migrations/*.sql`` in order, and runs
every self-checking ``supabase/tests/*.sql``. It is not a Supabase replacement:
Supabase's own schemas, extensions and pooler are absent.

    python e2e/local_postgres.py --data /tmp/raphael-pg          # prints the URL, applies migrations
    python e2e/local_postgres.py --data /tmp/raphael-pg --tests  # also runs supabase/tests/*.sql
    python e2e/local_postgres.py --data /tmp/raphael-pg --keep   # leave it running for other processes
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SUPABASE_STUBS = """
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;
-- Supabase's default grants on public, which the privilege tests then tighten.
grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;
create schema if not exists auth;
create or replace function auth.jwt() returns jsonb language sql stable
  as $$ select coalesce(nullif(current_setting('request.jwt.claims', true), ''), '{}')::jsonb $$;
"""


def start(data_dir: Path, keep: bool = False):
    try:
        import pgserver
    except ImportError:
        sys.exit("pgserver is not installed: pip install pgserver (local fallback only; CI uses the Supabase CLI)")
    return pgserver.get_server(str(data_dir), cleanup_mode=None if keep else "stop")


def apply_migrations(server) -> list[str]:
    """Reset the public/raphael_core state, then apply every migration in filename order."""
    server.psql("drop schema if exists raphael_core cascade; drop schema if exists public cascade; create schema public;")
    server.psql(SUPABASE_STUBS)
    # pgserver ships no contrib modules. pgcrypto is only declared for gen_random_uuid(),
    # which is built in since PostgreSQL 13, so that one statement is skipped locally.
    has_pgcrypto = bool(server.psql("select 1 from pg_available_extensions where name = 'pgcrypto'").count("1 row"))
    applied = []
    for path in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        if not has_pgcrypto:
            sql = sql.replace("create extension if not exists pgcrypto;", "")
        server.psql("\\set ON_ERROR_STOP on\n" + sql)
        applied.append(path.name)
    return applied


def run_sql_tests(server) -> list[str]:
    ran = []
    for path in sorted((ROOT / "supabase" / "tests").glob("*.sql")):
        server.psql("\\set ON_ERROR_STOP on\n" + path.read_text(encoding="utf-8"))
        ran.append(path.name)
    return ran


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True, help="data directory for the embedded Postgres")
    parser.add_argument("--keep", action="store_true", help="leave the server running after this command exits")
    parser.add_argument("--tests", action="store_true", help="also run supabase/tests/*.sql")
    args = parser.parse_args()
    server = start(args.data, args.keep)
    applied = apply_migrations(server)
    print(f"applied {len(applied)} migrations: {', '.join(applied)}", file=sys.stderr)
    if args.tests:
        print(f"ran {len(run_sql_tests(server))} SQL tests", file=sys.stderr)
    print(server.get_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
