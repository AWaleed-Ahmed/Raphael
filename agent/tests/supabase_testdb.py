"""Shared helpers for Vercel-mode tests that need the Supabase test database.

Tests skip unless RAPHAEL_TEST_DATABASE_URL points at a database with the
supabase/migrations applied (CI: the Supabase CLI's local Postgres 17).
"""

from __future__ import annotations

import os

import pytest

TEST_DATABASE_URL = os.environ.get("RAPHAEL_TEST_DATABASE_URL", "").strip()

requires_test_db = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="RAPHAEL_TEST_DATABASE_URL is not set (Supabase test database)"
)

CORE_TABLES = (
    "connectors",
    "session_access",
    "sessions",
    "oauth_states",
    "users",
    "tenant_repos",
    "tenants",
    "raw_events",
    "decisions",
    "runs",
    # Phase 4: generic tables for the remaining writers.
    "events",
    "kv",
    "final_patches",
)


def use_test_database(monkeypatch) -> str:
    """Point the stores at the test database and empty every core table."""
    import psycopg

    monkeypatch.setenv("RAPHAEL_DATABASE_URL", TEST_DATABASE_URL)
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute(
            "TRUNCATE " + ", ".join(f"raphael_core.{name}" for name in CORE_TABLES) + " RESTART IDENTITY CASCADE"
        )
    return TEST_DATABASE_URL


def query(sql: str, params: tuple = ()) -> list[tuple]:
    import psycopg

    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        return conn.execute(sql, params).fetchall()
