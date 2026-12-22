-- Store Ignis connector heartbeat metadata (version, contracts version, last poll time).
-- Additive nullable columns; existing connector rows keep working with NULL values.

alter table raphael_core.connectors
    add column if not exists connector_version text,
    add column if not exists contracts_version text,
    add column if not exists last_poll_at text;
