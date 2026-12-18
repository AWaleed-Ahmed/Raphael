-- Public hardening: the daily retention job (raphael_agent/tenant_data.py) deletes by age.
-- These indexes keep those deletes and the tenant-erasure lookups from scanning whole tables.
create index if not exists runs_stored_idx on raphael_core.runs (stored_at);
create index if not exists raw_events_stored_idx on raphael_core.raw_events (stored_at);
create index if not exists decisions_stored_idx on raphael_core.decisions (stored_at);
create index if not exists events_created_idx on raphael_core.events (created_at);
create index if not exists kv_namespace_updated_idx on raphael_core.kv (namespace, updated_at);
