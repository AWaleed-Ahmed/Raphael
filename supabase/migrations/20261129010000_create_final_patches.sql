-- Vercel mode, phase 3b: the validated patch from the connector-local fix loop.
-- Only ciphertext is stored. The AES-256-GCM key exists only in the deployment
-- environment (RAPHAEL_PATCH_ENCRYPTION_KEY); key_id identifies it without revealing it.
create table if not exists raphael_core.final_patches (
    run_id text primary key,
    key_id text not null check (length(key_id) = 16),
    nonce bytea not null check (octet_length(nonce) = 12),
    ciphertext bytea not null check (octet_length(ciphertext) > 16),
    digest text not null check (length(digest) = 64),
    created_at timestamptz not null default now()
);

alter table raphael_core.final_patches enable row level security;
revoke all on table raphael_core.final_patches from public, anon, authenticated;
