from __future__ import annotations

import sys
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[2] / "agent"
if str(AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOT))


# Optional re-run of the whole dispatch suite in Vercel mode (phase 3).
# With RAPHAEL_SHARED_STATE_SUITE=1 and RAPHAEL_TEST_DATABASE_URL set, every test
# runs with the orchestrator's Postgres-backed shared state and the Supabase run
# store, on an emptied database. Without the flag this fixture does nothing.
import os

import pytest

_SHARED_STATE_SUITE = os.environ.get("RAPHAEL_SHARED_STATE_SUITE") == "1"
_TEST_DB_URL = os.environ.get("RAPHAEL_TEST_DATABASE_URL", "").strip()


@pytest.fixture(autouse=True)
def _vercel_mode_shared_state(monkeypatch):
    if not _SHARED_STATE_SUITE:
        yield
        return
    if not _TEST_DB_URL:
        pytest.fail("RAPHAEL_SHARED_STATE_SUITE=1 needs RAPHAEL_TEST_DATABASE_URL")
    import psycopg

    monkeypatch.setenv("RAPHAEL_DATABASE_URL", _TEST_DB_URL)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_DISPATCH_STATE", "supabase")
    with psycopg.connect(_TEST_DB_URL, autocommit=True) as conn:
        conn.execute("TRUNCATE raphael_core.runs, raphael_core.decisions, raphael_core.raw_events RESTART IDENTITY")
        # Phase 3b: the encrypted final patches of the connector fix loop.
        conn.execute("TRUNCATE raphael_core.final_patches")
    if not os.environ.get("RAPHAEL_PATCH_ENCRYPTION_KEY"):
        import base64

        monkeypatch.setenv("RAPHAEL_PATCH_ENCRYPTION_KEY", base64.b64encode(os.urandom(32)).decode())
    yield
