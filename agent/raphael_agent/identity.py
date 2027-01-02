"""SQLite identity store: tenants, repositories, sessions and connector credentials.

See docs/auth-tenancy-design-2026-11-18.md. Credentials are stored only as
SHA-256 hashes. Reads never create the database, so until the first write every
lookup misses and callers fall back to environment-configured credentials.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SESSION_PREFIX = "rs_"
CONNECTOR_PREFIX = "rc_"
SESSION_TTL = timedelta(days=7)
OAUTH_STATE_TTL = timedelta(minutes=10)
ROLES = frozenset({"reader", "operator"})
HEARTBEAT_HEADER_RE = re.compile(r"^[0-9A-Za-z.+:-]{1,64}$")
CONNECTOR_HEARTBEAT_COLUMNS = ("connector_version", "contracts_version", "last_poll_at")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    github_account_id INTEGER UNIQUE,
    github_login TEXT,
    account_type TEXT,
    installation_id INTEGER UNIQUE,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    disabled_at TEXT
);
CREATE TABLE IF NOT EXISTS tenant_repos (
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    repo_full_name TEXT NOT NULL,
    PRIMARY KEY (tenant_id, repo_full_name)
);
CREATE TABLE IF NOT EXISTS users (
    github_user_id INTEGER PRIMARY KEY,
    github_login TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_sha256 TEXT PRIMARY KEY,
    github_user_id INTEGER NOT NULL REFERENCES users(github_user_id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS session_access (
    token_sha256 TEXT NOT NULL REFERENCES sessions(token_sha256),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    role TEXT NOT NULL,
    PRIMARY KEY (token_sha256, tenant_id)
);
CREATE TABLE IF NOT EXISTS oauth_states (
    state_sha256 TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE TABLE IF NOT EXISTS connectors (
    connector_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    token_sha256 TEXT NOT NULL UNIQUE,
    label TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT,
    connector_version TEXT,
    contracts_version TEXT,
    last_poll_at TEXT
);
"""


def sanitize_heartbeat_header(value: Any) -> str | None:
    """Accept Ignis heartbeat header values only when <=64 chars of [0-9A-Za-z.+:-]."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or not HEARTBEAT_HEADER_RE.fullmatch(cleaned):
        return None
    return cleaned


def parse_contracts_version(raw: str | None) -> tuple[int, int, int] | None:
    """Parse 'contracts-v1.6.2', 'v1.6.2', or '1.6.2' into (major, minor, patch)."""
    if not isinstance(raw, str):
        return None
    trimmed = raw.strip()
    if trimmed.startswith("contracts-"):
        trimmed = trimmed[len("contracts-"):]
    if trimmed.startswith("v"):
        trimmed = trimmed[1:]
    parts = trimmed.split(".")
    if len(parts) not in (2, 3) or any(not part.isdigit() for part in parts):
        return None
    major, minor = int(parts[0]), int(parts[1])
    patch = int(parts[2]) if len(parts) == 3 else 0
    return (major, minor, patch)


def contracts_compatible(connector_version: str | None, core_version: str | None) -> bool | None:
    """Mirror Ignis's handshake rule: same major, and core minor is not newer than connector.

    Returns None when either side did not report a contracts version.
    """
    if not connector_version or not core_version:
        return None
    conn_v = parse_contracts_version(connector_version)
    core_v = parse_contracts_version(core_version)
    if conn_v is None or core_v is None:
        return False
    return conn_v[0] == core_v[0] and conn_v[1] >= core_v[1]


def identity_db_path() -> Path:
    explicit = os.environ.get("RAPHAEL_IDENTITY_DB", "").strip()
    if explicit:
        return Path(explicit)
    root = Path(os.environ.get("RAPHAEL_AGENT_DATA_DIR") or ".raphael-agent-data")
    return root / "identity.sqlite3"


def db_only() -> bool:
    """Production profile: ignore environment-configured credentials entirely."""
    return os.environ.get("RAPHAEL_AUTH_SOURCE", "").strip().lower() == "db"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat()


class IdentityStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else identity_db_path()

    def _connect(self, *, create: bool) -> sqlite3.Connection | None:
        if not create and not self.path.is_file():
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(connectors)")}
        for column in CONNECTOR_HEARTBEAT_COLUMNS:
            if column not in existing:
                conn.execute(f"ALTER TABLE connectors ADD COLUMN {column} TEXT")
        return conn

    # Writes (used by the installation, connector and login flows).

    def upsert_tenant(
        self,
        tenant_id: str,
        *,
        installation_id: int,
        github_account_id: int,
        github_login: str,
        account_type: str,
    ) -> None:
        conn = self._connect(create=True)
        with conn:
            conn.execute(
                """INSERT INTO tenants (tenant_id, github_account_id, github_login, account_type,
                                        installation_id, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'active', ?)
                   ON CONFLICT(tenant_id) DO UPDATE SET
                     github_login = excluded.github_login, account_type = excluded.account_type,
                     installation_id = excluded.installation_id, status = 'active', disabled_at = NULL""",
                (tenant_id, github_account_id, github_login, account_type, installation_id, _iso(_now())),
            )
        conn.close()

    def set_tenant_repos(self, tenant_id: str, repos: list[str]) -> None:
        conn = self._connect(create=True)
        with conn:
            conn.execute("DELETE FROM tenant_repos WHERE tenant_id = ?", (tenant_id,))
            conn.executemany(
                "INSERT INTO tenant_repos (tenant_id, repo_full_name) VALUES (?, ?)",
                [(tenant_id, repo.lower()) for repo in sorted(set(repos))],
            )
        conn.close()

    def update_tenant_repos(
        self, tenant_id: str, *, added: list[str], removed: list[str]
    ) -> None:
        conn = self._connect(create=True)
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO tenant_repos (tenant_id, repo_full_name) VALUES (?, ?)",
                [(tenant_id, repo.lower()) for repo in added],
            )
            conn.executemany(
                "DELETE FROM tenant_repos WHERE tenant_id = ? AND repo_full_name = ?",
                [(tenant_id, repo.lower()) for repo in removed],
            )
        conn.close()

    def disable_tenant(self, tenant_id: str) -> None:
        conn = self._connect(create=True)
        now = _iso(_now())
        with conn:
            conn.execute(
                "UPDATE tenants SET status = 'disabled', disabled_at = ? WHERE tenant_id = ?",
                (now, tenant_id),
            )
            conn.execute(
                "UPDATE connectors SET revoked_at = ? WHERE tenant_id = ? AND revoked_at IS NULL",
                (now, tenant_id),
            )
        conn.close()

    def create_session(
        self, github_user_id: int, github_login: str, access: dict[str, str]
    ) -> str:
        if any(role not in ROLES for role in access.values()):
            raise ValueError("unknown session role")
        token = SESSION_PREFIX + secrets.token_urlsafe(32)
        digest, now = token_hash(token), _now()
        conn = self._connect(create=True)
        with conn:
            conn.execute(
                """INSERT INTO users (github_user_id, github_login, created_at, last_login_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(github_user_id) DO UPDATE SET
                     github_login = excluded.github_login, last_login_at = excluded.last_login_at""",
                (github_user_id, github_login, _iso(now), _iso(now)),
            )
            conn.execute(
                "INSERT INTO sessions (token_sha256, github_user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (digest, github_user_id, _iso(now), _iso(now + SESSION_TTL)),
            )
            conn.executemany(
                "INSERT INTO session_access (token_sha256, tenant_id, role) VALUES (?, ?, ?)",
                [(digest, tenant, role) for tenant, role in sorted(access.items())],
            )
        conn.close()
        return token

    def revoke_session(self, token: str) -> None:
        conn = self._connect(create=False)
        if conn is None:
            return
        with conn:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE token_sha256 = ? AND revoked_at IS NULL",
                (_iso(_now()), token_hash(token)),
            )
        conn.close()

    def create_oauth_state(self) -> str:
        state = secrets.token_urlsafe(32)
        conn = self._connect(create=True)
        with conn:
            conn.execute(
                "INSERT INTO oauth_states (state_sha256, expires_at) VALUES (?, ?)",
                (token_hash(state), _iso(_now() + OAUTH_STATE_TTL)),
            )
        conn.close()
        return state

    def consume_oauth_state(self, state: str) -> bool:
        """True exactly once per unexpired state (login CSRF protection)."""
        conn = self._connect(create=False)
        if conn is None:
            return False
        now = _iso(_now())
        with conn:
            cursor = conn.execute(
                """UPDATE oauth_states SET used_at = ?
                   WHERE state_sha256 = ? AND used_at IS NULL AND expires_at > ?""",
                (now, token_hash(state), now),
            )
        conn.close()
        return cursor.rowcount == 1

    def session_info(self, token: str) -> dict[str, Any] | None:
        """User and active tenants for a live session (for /v1/me)."""
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            user = conn.execute(
                """SELECT u.github_user_id, u.github_login, s.expires_at FROM sessions s
                   JOIN users u ON u.github_user_id = s.github_user_id
                   WHERE s.token_sha256 = ? AND s.revoked_at IS NULL AND s.expires_at > ?""",
                (token_hash(token), _iso(_now())),
            ).fetchone()
            if user is None:
                return None
            tenants = conn.execute(
                """SELECT a.tenant_id, a.role, t.github_login, t.account_type, t.installation_id FROM session_access a
                   JOIN tenants t ON t.tenant_id = a.tenant_id AND t.status = 'active'
                   WHERE a.token_sha256 = ? ORDER BY t.github_login""",
                (token_hash(token),),
            ).fetchall()
        finally:
            conn.close()
        return {
            "github_user_id": user["github_user_id"],
            "github_login": user["github_login"],
            "expires_at": user["expires_at"],
            "tenants": [dict(row) for row in tenants],
        }

    def tenant_ids_for_installations(self, installation_ids: list[int]) -> dict[int, str]:
        """Active tenants among the given installation IDs."""
        conn = self._connect(create=False)
        if conn is None or not installation_ids:
            if conn is not None:
                conn.close()
            return {}
        try:
            marks = ",".join("?" for _ in installation_ids)
            rows = conn.execute(
                f"""SELECT installation_id, tenant_id FROM tenants
                    WHERE status = 'active' AND installation_id IN ({marks})""",
                list(installation_ids),
            ).fetchall()
        finally:
            conn.close()
        return {row["installation_id"]: row["tenant_id"] for row in rows}

    def create_connector(
        self, tenant_id: str, *, label: str = "", created_by: int | None = None
    ) -> tuple[str, str]:
        token = CONNECTOR_PREFIX + secrets.token_urlsafe(32)
        connector_id = "conn_" + secrets.token_hex(8)
        conn = self._connect(create=True)
        with conn:
            conn.execute(
                """INSERT INTO connectors (connector_id, tenant_id, token_sha256, label, created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (connector_id, tenant_id, token_hash(token), label, created_by, _iso(_now())),
            )
        conn.close()
        return connector_id, token

    def list_connectors(self, tenant_id: str) -> list[dict[str, Any]]:
        """Connector metadata for one tenant, newest first. Never includes hashes."""
        conn = self._connect(create=False)
        if conn is None:
            return []
        try:
            rows = conn.execute(
                """SELECT connector_id, label, created_at, last_used_at, revoked_at,
                          connector_version, contracts_version, last_poll_at
                   FROM connectors WHERE tenant_id = ? ORDER BY created_at DESC, connector_id""",
                (tenant_id,),
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def revoke_connector(self, tenant_id: str, connector_id: str) -> bool:
        conn = self._connect(create=False)
        if conn is None:
            return False
        with conn:
            cursor = conn.execute(
                """UPDATE connectors SET revoked_at = ?
                   WHERE tenant_id = ? AND connector_id = ? AND revoked_at IS NULL""",
                (_iso(_now()), tenant_id, connector_id),
            )
        conn.close()
        return cursor.rowcount == 1

    # Reads (used on every authenticated request).

    def session_principal(self, token: str, tenant_id: str | None) -> dict[str, Any] | None:
        """Return tenant, role and repositories for a live session, or None.

        ``tenant_id`` selects among the session's tenants; it may be omitted
        only when the session grants exactly one tenant.
        """
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            rows = conn.execute(
                """SELECT a.tenant_id, a.role FROM sessions s
                   JOIN session_access a ON a.token_sha256 = s.token_sha256
                   JOIN tenants t ON t.tenant_id = a.tenant_id AND t.status = 'active'
                   WHERE s.token_sha256 = ? AND s.revoked_at IS NULL AND s.expires_at > ?""",
                (token_hash(token), _iso(_now())),
            ).fetchall()
            if tenant_id is None:
                if len(rows) != 1:
                    return None
                selected = rows[0]
            else:
                selected = next((row for row in rows if row["tenant_id"] == tenant_id), None)
                if selected is None:
                    return None
            repos = [
                row["repo_full_name"]
                for row in conn.execute(
                    "SELECT repo_full_name FROM tenant_repos WHERE tenant_id = ? ORDER BY repo_full_name",
                    (selected["tenant_id"],),
                )
            ]
        finally:
            conn.close()
        if not repos:
            return None
        return {"tenant_id": selected["tenant_id"], "role": selected["role"], "repositories": repos}

    def tenant_installation(self, tenant_id: str) -> tuple[bool, int | None]:
        """(known, installation_id) for an active tenant; (False, None) when the tenant is unknown or disabled."""
        conn = self._connect(create=False)
        if conn is None:
            return False, None
        try:
            row = conn.execute(
                "SELECT installation_id FROM tenants WHERE tenant_id = ? AND status = 'active'", (tenant_id,)
            ).fetchone()
        finally:
            conn.close()
        return (False, None) if row is None else (True, row["installation_id"])

    def has_active_installation(self) -> bool:
        """True when at least one active tenant has a GitHub App installation ID."""
        conn = self._connect(create=False)
        if conn is None:
            return False
        try:
            row = conn.execute(
                "SELECT 1 FROM tenants WHERE status = 'active' AND installation_id IS NOT NULL LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        return row is not None

    def tenant_status(self, tenant_id: str) -> str | None:
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            row = conn.execute("SELECT status FROM tenants WHERE tenant_id = ?", (tenant_id,)).fetchone()
        finally:
            conn.close()
        return None if row is None else row["status"]

    def purge_expired_sessions(self, days: int) -> dict[str, int]:
        """Retention: drop sessions that expired more than ``days`` ago and stale OAuth states."""
        conn = self._connect(create=False)
        if conn is None:
            return {"identity_sessions": 0, "identity_oauth_states": 0}
        cutoff = _iso(_now() - timedelta(days=days))
        with conn:
            tokens = [
                row["token_sha256"]
                for row in conn.execute(
                    "SELECT token_sha256 FROM sessions WHERE expires_at < ?", (cutoff,)
                ).fetchall()
            ]
            for token in tokens:
                conn.execute("DELETE FROM session_access WHERE token_sha256 = ?", (token,))
                conn.execute("DELETE FROM sessions WHERE token_sha256 = ?", (token,))
            states = conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (cutoff,)).rowcount
        conn.close()
        return {"identity_sessions": len(tokens), "identity_oauth_states": states}

    def tenant_repositories(self, tenant_id: str) -> list[str]:
        """Selected repositories of an active tenant; empty for unknown or inactive ones."""
        conn = self._connect(create=False)
        if conn is None:
            return []
        try:
            rows = conn.execute(
                """SELECT r.repo_full_name FROM tenant_repos r
                   JOIN tenants t ON t.tenant_id = r.tenant_id AND t.status = 'active'
                   WHERE r.tenant_id = ? ORDER BY r.repo_full_name""",
                (tenant_id,),
            ).fetchall()
        finally:
            conn.close()
        return [row["repo_full_name"] for row in rows]

    def delete_tenant_identity(self, tenant_id: str) -> dict[str, int]:
        """Remove everything the identity store holds for one tenant.

        Deletes its connectors, repositories, session grants and the sessions that
        only existed for it. The tenant row stays as a bare tombstone (status
        ``disabled``, no login or installation) so a reinstall can reactivate it.
        """
        conn = self._connect(create=False)
        if conn is None:
            return {"connectors": 0, "repositories": 0, "session_access": 0, "sessions": 0}
        counts: dict[str, int] = {}
        with conn:
            tokens = [
                row["token_sha256"]
                for row in conn.execute(
                    "SELECT token_sha256 FROM session_access WHERE tenant_id = ?", (tenant_id,)
                ).fetchall()
            ]
            counts["connectors"] = conn.execute(
                "DELETE FROM connectors WHERE tenant_id = ?", (tenant_id,)
            ).rowcount
            counts["repositories"] = conn.execute(
                "DELETE FROM tenant_repos WHERE tenant_id = ?", (tenant_id,)
            ).rowcount
            counts["session_access"] = conn.execute(
                "DELETE FROM session_access WHERE tenant_id = ?", (tenant_id,)
            ).rowcount
            removed = 0
            for token in tokens:
                still = conn.execute(
                    "SELECT 1 FROM session_access WHERE token_sha256 = ? LIMIT 1", (token,)
                ).fetchone()
                if still is None:
                    removed += conn.execute(
                        "DELETE FROM sessions WHERE token_sha256 = ?", (token,)
                    ).rowcount
            counts["sessions"] = removed
            conn.execute(
                """UPDATE tenants SET status = 'disabled', github_login = NULL, installation_id = NULL,
                   disabled_at = ? WHERE tenant_id = ?""",
                (_iso(_now()), tenant_id),
            )
        conn.close()
        return counts

    def tenant_for_repo(self, installation_id: int, repo_full_name: str) -> str | None:
        """Active tenant that owns ``installation_id`` and has the repo selected."""
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            row = conn.execute(
                """SELECT t.tenant_id FROM tenants t
                   JOIN tenant_repos r ON r.tenant_id = t.tenant_id
                   WHERE t.installation_id = ? AND t.status = 'active' AND r.repo_full_name = ?""",
                (installation_id, repo_full_name.lower()),
            ).fetchone()
        finally:
            conn.close()
        return None if row is None else row["tenant_id"]

    def record_connector_heartbeat(
        self,
        connector_id: str,
        *,
        connector_version: str | None = None,
        contracts_version: str | None = None,
        last_poll_at: str | None = None,
    ) -> bool:
        """Stamp last_used_at and any valid Ignis heartbeat metadata for an active connector."""
        conn = self._connect(create=False)
        if conn is None:
            return False
        version = sanitize_heartbeat_header(connector_version)
        contracts = sanitize_heartbeat_header(contracts_version)
        polled = sanitize_heartbeat_header(last_poll_at)
        try:
            with conn:
                cursor = conn.execute(
                    """UPDATE connectors
                       SET last_used_at = ?,
                           connector_version = COALESCE(?, connector_version),
                           contracts_version = COALESCE(?, contracts_version),
                           last_poll_at = COALESCE(?, last_poll_at)
                       WHERE connector_id = ? AND revoked_at IS NULL""",
                    (_iso(_now()), version, contracts, polled, connector_id),
                )
        finally:
            conn.close()
        return cursor.rowcount == 1

    def connector_principal(
        self,
        token: str,
        *,
        connector_version: str | None = None,
        contracts_version: str | None = None,
        last_poll_at: str | None = None,
    ) -> dict[str, str] | None:
        conn = self._connect(create=False)
        if conn is None:
            return None
        digest = token_hash(token)
        version = sanitize_heartbeat_header(connector_version)
        contracts = sanitize_heartbeat_header(contracts_version)
        polled = sanitize_heartbeat_header(last_poll_at)
        try:
            row = conn.execute(
                """SELECT c.connector_id, c.tenant_id FROM connectors c
                   JOIN tenants t ON t.tenant_id = c.tenant_id AND t.status = 'active'
                   WHERE c.token_sha256 = ? AND c.revoked_at IS NULL""",
                (digest,),
            ).fetchone()
            if row is not None:
                with conn:
                    conn.execute(
                        """UPDATE connectors
                           SET last_used_at = ?,
                               connector_version = COALESCE(?, connector_version),
                               contracts_version = COALESCE(?, contracts_version),
                               last_poll_at = COALESCE(?, last_poll_at)
                           WHERE token_sha256 = ?""",
                        (_iso(_now()), version, contracts, polled, digest),
                    )
        finally:
            conn.close()
        return None if row is None else {"tenant_id": row["tenant_id"], "connector_id": row["connector_id"]}


def open_identity_store() -> IdentityStore:
    """Factory: SQLite (default) or Supabase when RAPHAEL_IDENTITY_STORE=supabase (Vercel mode)."""
    if os.environ.get("RAPHAEL_IDENTITY_STORE", "sqlite").strip().lower() == "supabase":
        from raphael_agent.store.supabase_identity import SupabaseIdentityStore

        return SupabaseIdentityStore()
    return IdentityStore()
