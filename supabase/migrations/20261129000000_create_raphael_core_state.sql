-- Vercel mode, phase 2 (docs/vercel-supabase-plan-2026-11-29.md).
-- Core state for raphael-core running serverless. It lives in its own schema:
-- the Data API only exposes `public`, and anon/authenticated get no access at all.
-- Column names mirror the SQLite schemas so identity SQL is reused unchanged.

create schema if not exists raphael_core;
revoke all on schema raphael_core from public, anon, authenticated;

-- Run store (agent/raphael_agent/store/sqlite_run_store.py)
create table if not exists raphael_core.runs (
    run_id text primary key,
    fingerprint text,
    tenant_id text,
    status text,
    updated_at text,
    payload jsonb not null,
    stored_at timestamptz not null default now()
);
create index if not exists runs_tenant_idx on raphael_core.runs (tenant_id);
create index if not exists runs_fingerprint_idx on raphael_core.runs (fingerprint);
create index if not exists runs_updated_idx on raphael_core.runs (updated_at);

create table if not exists raphael_core.decisions (
    id bigserial primary key,
    decided_at text,
    payload jsonb not null,
    stored_at timestamptz not null default now()
);

create table if not exists raphael_core.raw_events (
    event_id text primary key,
    content bytea not null,
    stored_at timestamptz not null default now()
);

-- Identity store (agent/raphael_agent/identity.py)
create table if not exists raphael_core.tenants (
    tenant_id text primary key,
    github_account_id bigint unique,
    github_login text,
    account_type text,
    installation_id bigint unique,
    status text not null default 'active',
    created_at text not null,
    disabled_at text
);
create table if not exists raphael_core.tenant_repos (
    tenant_id text not null references raphael_core.tenants (tenant_id),
    repo_full_name text not null,
    primary key (tenant_id, repo_full_name)
);
create table if not exists raphael_core.users (
    github_user_id bigint primary key,
    github_login text not null,
    created_at text not null,
    last_login_at text
);
create table if not exists raphael_core.sessions (
    token_sha256 text primary key,
    github_user_id bigint not null references raphael_core.users (github_user_id),
    created_at text not null,
    expires_at text not null,
    revoked_at text
);
create table if not exists raphael_core.session_access (
    token_sha256 text not null references raphael_core.sessions (token_sha256),
    tenant_id text not null references raphael_core.tenants (tenant_id),
    role text not null,
    primary key (token_sha256, tenant_id)
);
create table if not exists raphael_core.oauth_states (
    state_sha256 text primary key,
    expires_at text not null,
    used_at text
);
create table if not exists raphael_core.connectors (
    connector_id text primary key,
    tenant_id text not null references raphael_core.tenants (tenant_id),
    token_sha256 text not null unique,
    label text,
    created_by bigint,
    created_at text not null,
    last_used_at text,
    revoked_at text
);

-- Defense in depth: RLS on with no policies, and no table privileges for API roles.
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'raphael_core' loop
    execute format('alter table raphael_core.%I enable row level security', t.tablename);
    execute format('revoke all on table raphael_core.%I from public, anon, authenticated', t.tablename);
  end loop;
end $$;
revoke all on all sequences in schema raphael_core from public, anon, authenticated;
alter default privileges in schema raphael_core revoke all on tables from public, anon, authenticated;
alter default privileges in schema raphael_core revoke all on sequences from public, anon, authenticated;
