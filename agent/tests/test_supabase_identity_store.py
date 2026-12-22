"""Vercel mode, phase 2: the existing identity-store behavior holds on Supabase.

The backend-agnostic tests from test_identity_store.py run here unchanged,
against SupabaseIdentityStore. SQLite-file specifics have Postgres equivalents.
"""

from __future__ import annotations

import pytest

from raphael_agent.identity import open_identity_store, token_hash
from raphael_agent.store.supabase_identity import SupabaseIdentityStore, translate
from tests import test_identity_store as base
from tests.supabase_testdb import query, requires_test_db, use_test_database

pytestmark = requires_test_db

# Re-run every portable identity test against Supabase (same bodies, new fixture).
PORTABLE = (
    "test_session_principal_uses_tenant_repos_and_role",
    "test_session_requires_tenant_choice_when_it_grants_several",
    "test_session_cannot_reach_ungranted_tenant",
    "test_unknown_role_is_rejected",
    "test_revoked_and_expired_sessions_stop_working",
    "test_tenant_without_repos_grants_nothing",
    "test_connector_lifecycle",
    "test_connector_heartbeat_stores_valid_headers_and_preserves_on_omission",
    "test_disabling_tenant_blocks_sessions_and_revokes_connectors",
    "test_incremental_repo_updates",
    "test_session_info_lists_active_tenants",
    "test_tenant_ids_for_installations_skips_unknown_and_disabled",
)
for _name in PORTABLE:
    globals()[_name] = getattr(base, _name)


@pytest.fixture
def store(monkeypatch):
    use_test_database(monkeypatch)
    s = SupabaseIdentityStore()
    s.upsert_tenant("gh-100", installation_id=1, github_account_id=100, github_login="acme", account_type="Organization")
    s.set_tenant_repos("gh-100", ["Acme/API", "acme/web"])
    s.upsert_tenant("gh-200", installation_id=2, github_account_id=200, github_login="solo", account_type="User")
    s.set_tenant_repos("gh-200", ["solo/app"])
    return s


def test_tokens_are_stored_only_as_hashes(store):
    session = store.create_session(7, "octo", {"gh-100": "operator"})
    _, connector = store.create_connector("gh-100", label="laptop")
    stored = {row[0] for row in query(
        "SELECT token_sha256 FROM raphael_core.sessions UNION SELECT token_sha256 FROM raphael_core.connectors")}
    assert stored == {token_hash(session), token_hash(connector)}
    dump = str(query("SELECT row_to_json(s)::text FROM raphael_core.sessions s")) + str(
        query("SELECT row_to_json(c)::text FROM raphael_core.connectors c"))
    assert session not in dump and connector not in dump


def test_connector_records_last_use(store):
    _, token = store.create_connector("gh-100")
    store.connector_principal(token)
    assert query("SELECT last_used_at FROM raphael_core.connectors")[0][0] is not None


def test_oauth_state_is_single_use_on_postgres(store):
    state = store.create_oauth_state()
    assert store.consume_oauth_state(state) is True
    assert store.consume_oauth_state(state) is False
    assert store.consume_oauth_state("forged") is False


def test_failed_transaction_rolls_back(store):
    # A foreign-key violation inside 'with conn' must leave nothing behind.
    with pytest.raises(Exception):
        store.create_connector("gh-missing")
    assert query("SELECT count(*) FROM raphael_core.connectors")[0][0] == 0


def test_factory_selects_supabase(monkeypatch, store):
    monkeypatch.setenv("RAPHAEL_IDENTITY_STORE", "supabase")
    assert isinstance(open_identity_store(), SupabaseIdentityStore)
    monkeypatch.delenv("RAPHAEL_IDENTITY_STORE")
    assert not isinstance(open_identity_store(), SupabaseIdentityStore)


@pytest.mark.parametrize("sql,expected", [
    ("SELECT a FROM t WHERE b = ? AND c = ?", "SELECT a FROM t WHERE b = %s AND c = %s"),
    ("INSERT OR IGNORE INTO tenant_repos (a, b) VALUES (?, ?)",
     "INSERT INTO tenant_repos (a, b) VALUES (%s, %s) ON CONFLICT DO NOTHING"),
])
def test_sql_translation(sql, expected):
    assert translate(sql) == expected
