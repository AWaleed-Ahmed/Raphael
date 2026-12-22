"""Identity store: hashed credentials, expiry, revocation and tenant scoping."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest

from raphael_agent import identity
from raphael_agent.identity import (
    IdentityStore,
    contracts_compatible,
    sanitize_heartbeat_header,
    token_hash,
)


@pytest.fixture
def store(tmp_path):
    s = IdentityStore(tmp_path / "identity.sqlite3")
    s.upsert_tenant("gh-100", installation_id=1, github_account_id=100, github_login="acme", account_type="Organization")
    s.set_tenant_repos("gh-100", ["Acme/API", "acme/web"])
    s.upsert_tenant("gh-200", installation_id=2, github_account_id=200, github_login="solo", account_type="User")
    s.set_tenant_repos("gh-200", ["solo/app"])
    return s


def test_reads_do_not_create_the_database(tmp_path):
    s = IdentityStore(tmp_path / "missing.sqlite3")
    assert s.session_principal("rs_anything", None) is None
    assert s.connector_principal("rc_anything") is None
    s.revoke_session("rs_anything")
    assert s.revoke_connector("gh-100", "conn_x") is False
    assert not (tmp_path / "missing.sqlite3").exists()


def test_tokens_are_stored_only_as_hashes(store):
    session = store.create_session(7, "octo", {"gh-100": "operator"})
    _, connector = store.create_connector("gh-100", label="laptop")
    raw = store.path.read_bytes()
    assert session.encode() not in raw and connector.encode() not in raw
    with sqlite3.connect(store.path) as conn:
        hashes = {row[0] for row in conn.execute("SELECT token_sha256 FROM sessions UNION SELECT token_sha256 FROM connectors")}
    assert hashes == {token_hash(session), token_hash(connector)}


def test_session_principal_uses_tenant_repos_and_role(store):
    token = store.create_session(7, "octo", {"gh-100": "operator", "gh-200": "reader"})
    assert token.startswith("rs_")
    assert store.session_principal(token, "gh-100") == {
        "tenant_id": "gh-100", "role": "operator", "repositories": ["acme/api", "acme/web"],
    }
    assert store.session_principal(token, "gh-200")["role"] == "reader"


def test_session_requires_tenant_choice_when_it_grants_several(store):
    several = store.create_session(7, "octo", {"gh-100": "operator", "gh-200": "reader"})
    single = store.create_session(8, "solo", {"gh-200": "operator"})
    assert store.session_principal(several, None) is None
    assert store.session_principal(single, None)["tenant_id"] == "gh-200"


def test_session_cannot_reach_ungranted_tenant(store):
    token = store.create_session(7, "octo", {"gh-200": "reader"})
    assert store.session_principal(token, "gh-100") is None


def test_unknown_role_is_rejected(store):
    with pytest.raises(ValueError):
        store.create_session(7, "octo", {"gh-100": "admin"})


def test_revoked_and_expired_sessions_stop_working(store, monkeypatch):
    revoked = store.create_session(7, "octo", {"gh-100": "operator"})
    store.revoke_session(revoked)
    assert store.session_principal(revoked, "gh-100") is None

    monkeypatch.setattr(identity, "SESSION_TTL", timedelta(seconds=-1))
    expired = store.create_session(7, "octo", {"gh-100": "operator"})
    assert store.session_principal(expired, "gh-100") is None


def test_tenant_without_repos_grants_nothing(store):
    store.set_tenant_repos("gh-200", [])
    token = store.create_session(8, "solo", {"gh-200": "operator"})
    assert store.session_principal(token, "gh-200") is None


def test_connector_lifecycle(store):
    connector_id, token = store.create_connector("gh-100", label="cluster-a", created_by=7)
    assert token.startswith("rc_")
    assert store.connector_principal(token) == {"tenant_id": "gh-100", "connector_id": connector_id}
    assert store.revoke_connector("gh-200", connector_id) is False  # wrong tenant
    assert store.revoke_connector("gh-100", connector_id) is True
    assert store.connector_principal(token) is None
    assert store.revoke_connector("gh-100", connector_id) is False  # already revoked


def test_list_connectors_is_tenant_scoped_and_hides_hashes(store):
    first, _ = store.create_connector("gh-100", label="a")
    second, _ = store.create_connector("gh-100", label="b")
    store.create_connector("gh-200", label="other")
    store.revoke_connector("gh-100", first)
    listed = store.list_connectors("gh-100")
    assert {row["connector_id"] for row in listed} == {first, second}
    assert all(
        set(row) == {
            "connector_id", "label", "created_at", "last_used_at", "revoked_at",
            "connector_version", "contracts_version", "last_poll_at",
        }
        for row in listed
    )
    assert next(row for row in listed if row["connector_id"] == first)["revoked_at"] is not None
    assert IdentityStore(store.path.with_name("absent.sqlite3")).list_connectors("gh-100") == []


def test_connector_records_last_use(store):
    _, token = store.create_connector("gh-100")
    store.connector_principal(token)
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT last_used_at FROM connectors").fetchone()[0] is not None


def test_connector_heartbeat_stores_valid_headers_and_preserves_on_omission(store):
    cid, token = store.create_connector("gh-100", label="cluster-a")
    # First poll: no X-Ignis-Last-Poll-At yet.
    assert store.connector_principal(
        token, connector_version="0.1.0", contracts_version="1.6.2", last_poll_at=None
    ) == {"tenant_id": "gh-100", "connector_id": cid}
    row = store.list_connectors("gh-100")[0]
    assert row["connector_version"] == "0.1.0"
    assert row["contracts_version"] == "1.6.2"
    assert row["last_poll_at"] is None

    # Second poll adds last_poll_at; invalid values are ignored without clobbering stored ones.
    store.connector_principal(
        token,
        connector_version="bad value with spaces",
        contracts_version="x" * 65,
        last_poll_at="2026-12-22T20:00:00Z",
    )
    row = store.list_connectors("gh-100")[0]
    assert row["connector_version"] == "0.1.0"
    assert row["contracts_version"] == "1.6.2"
    assert row["last_poll_at"] == "2026-12-22T20:00:00Z"

    # Explicit record_connector_heartbeat updates active connectors and skips revoked ones.
    assert store.record_connector_heartbeat(
        cid, connector_version="0.2.0", contracts_version="1.7.0", last_poll_at="2026-12-22T20:01:00Z"
    ) is True
    row = store.list_connectors("gh-100")[0]
    assert row["connector_version"] == "0.2.0"
    assert row["contracts_version"] == "1.7.0"
    assert row["last_poll_at"] == "2026-12-22T20:01:00Z"
    store.revoke_connector("gh-100", cid)
    assert store.record_connector_heartbeat(cid, connector_version="0.3.0") is False


def test_existing_sqlite_connectors_table_migrates_heartbeat_columns(tmp_path):
    db = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.executescript(
            """
            CREATE TABLE tenants (
                tenant_id TEXT PRIMARY KEY, github_account_id INTEGER UNIQUE, github_login TEXT,
                account_type TEXT, installation_id INTEGER UNIQUE, status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL, disabled_at TEXT
            );
            CREATE TABLE connectors (
                connector_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, token_sha256 TEXT NOT NULL UNIQUE,
                label TEXT, created_by INTEGER, created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT
            );
            INSERT INTO tenants (tenant_id, status, created_at) VALUES ('gh-100', 'active', '2026-01-01T00:00:00Z');
            INSERT INTO connectors (connector_id, tenant_id, token_sha256, label, created_at)
            VALUES ('conn_legacy', 'gh-100', 'abc', 'old', '2026-01-01T00:00:00Z');
            """
        )
    migrated = IdentityStore(db)
    listed = migrated.list_connectors("gh-100")
    assert listed == [{
        "connector_id": "conn_legacy", "label": "old", "created_at": "2026-01-01T00:00:00Z",
        "last_used_at": None, "revoked_at": None,
        "connector_version": None, "contracts_version": None, "last_poll_at": None,
    }]


@pytest.mark.parametrize("raw,expected", [
    ("0.1.0", "0.1.0"),
    ("contracts-v1.6.2", "contracts-v1.6.2"),
    ("2026-12-22T20:00:00+00:00", "2026-12-22T20:00:00+00:00"),
    ("a" * 64, "a" * 64),
    ("a" * 65, None),
    ("", None),
    ("   ", None),
    ("0.1.0; drop table", None),
    ("0.1.0\nEvil: 1", None),
    (None, None),
])
def test_sanitize_heartbeat_header(raw, expected):
    assert sanitize_heartbeat_header(raw) == expected


@pytest.mark.parametrize("connector,core,expected", [
    ("1.6.2", "contracts-v1.6.2", True),
    ("1.6.2", "1.6.0", True),
    ("1.6.2", "1.5.0", True),
    ("1.6.2", "1.6.9", True),
    ("1.7.0", "contracts-v1.6.2", True),
    ("1.5.0", "contracts-v1.6.2", False),
    ("2.0.0", "contracts-v1.6.2", False),
    ("garbage", "contracts-v1.6.2", False),
    (None, "contracts-v1.6.2", None),
    ("1.6.2", None, None),
])
def test_contracts_compatibility_rules(connector, core, expected):
    assert contracts_compatible(connector, core) is expected


def test_disabling_tenant_blocks_sessions_and_revokes_connectors(store):
    session = store.create_session(7, "octo", {"gh-100": "operator"})
    _, connector = store.create_connector("gh-100")
    store.disable_tenant("gh-100")
    assert store.session_principal(session, "gh-100") is None
    assert store.connector_principal(connector) is None
    # Reinstalling reactivates the tenant but not the revoked connector.
    store.upsert_tenant("gh-100", installation_id=3, github_account_id=100, github_login="acme", account_type="Organization")
    assert store.session_principal(session, "gh-100") is not None
    assert store.connector_principal(connector) is None


def test_incremental_repo_updates(store):
    store.update_tenant_repos("gh-100", added=["Acme/Jobs", "acme/api"], removed=["acme/web"])
    token = store.create_session(7, "octo", {"gh-100": "operator"})
    assert store.session_principal(token, "gh-100")["repositories"] == ["acme/api", "acme/jobs"]


def test_tenant_for_repo_requires_matching_installation_and_active_tenant(store):
    assert store.tenant_for_repo(1, "ACME/api") == "gh-100"
    assert store.tenant_for_repo(2, "acme/api") is None      # other installation
    assert store.tenant_for_repo(1, "acme/unlisted") is None  # repo not selected
    store.disable_tenant("gh-100")
    assert store.tenant_for_repo(1, "acme/api") is None
    assert IdentityStore(store.path.with_name("absent.sqlite3")).tenant_for_repo(1, "acme/api") is None


def test_oauth_state_is_single_use_and_expires(store, monkeypatch):
    state = store.create_oauth_state()
    assert store.consume_oauth_state(state) is True
    assert store.consume_oauth_state(state) is False
    assert store.consume_oauth_state("forged") is False
    monkeypatch.setattr(identity, "OAUTH_STATE_TTL", timedelta(seconds=-1))
    assert store.consume_oauth_state(store.create_oauth_state()) is False
    assert IdentityStore(store.path.with_name("absent.sqlite3")).consume_oauth_state(state) is False


def test_session_info_lists_active_tenants(store):
    token = store.create_session(7, "octo", {"gh-100": "operator", "gh-200": "reader"})
    store.disable_tenant("gh-200")
    info = store.session_info(token)
    assert info["github_login"] == "octo" and info["github_user_id"] == 7
    assert info["tenants"] == [{"tenant_id": "gh-100", "role": "operator", "github_login": "acme",
                                "account_type": "Organization", "installation_id": 1}]
    store.revoke_session(token)
    assert store.session_info(token) is None


def test_tenant_ids_for_installations_skips_unknown_and_disabled(store):
    store.disable_tenant("gh-200")
    assert store.tenant_ids_for_installations([1, 2, 999]) == {1: "gh-100"}
    assert store.tenant_ids_for_installations([]) == {}


def test_default_path_follows_data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("RAPHAEL_IDENTITY_DB", raising=False)
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    assert identity.identity_db_path() == tmp_path / "identity.sqlite3"
    monkeypatch.setenv("RAPHAEL_IDENTITY_DB", str(tmp_path / "custom.db"))
    assert identity.identity_db_path() == tmp_path / "custom.db"
