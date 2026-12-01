-- Vercel mode, phase 4: generic tables for the remaining file writers.
create table if not exists raphael_core.events (
    id bigint generated always as identity primary key,
    stream text not null check (length(stream) between 1 and 64),
    payload jsonb not null,
    created_at timestamptz not null default now()
);
create index if not exists events_stream_id on raphael_core.events (stream, id);
create index if not exists events_payload on raphael_core.events using gin (payload jsonb_path_ops);

create table if not exists raphael_core.kv (
    namespace text not null check (length(namespace) between 1 and 64),
    key text not null check (length(key) between 1 and 1024),
    value jsonb not null,
    updated_at timestamptz not null default now(),
    primary key (namespace, key)
);

alter table raphael_core.events enable row level security;
alter table raphael_core.kv enable row level security;
revoke all on table raphael_core.events, raphael_core.kv from public, anon, authenticated;
revoke all on all sequences in schema raphael_core from public, anon, authenticated;
