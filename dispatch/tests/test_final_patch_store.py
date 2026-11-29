"""Phase 3b on Supabase: the validated patch is ciphertext at rest and survives instance changes.

Skipped unless RAPHAEL_TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest

DB_URL = os.environ.get("RAPHAEL_TEST_DATABASE_URL", "").strip()
pytestmark = pytest.mark.skipif(not DB_URL, reason="RAPHAEL_TEST_DATABASE_URL is not set")

from raphael_dispatch import fix_loop  # noqa: E402
from raphael_dispatch.orchestrator import AgentHooks, Orchestrator  # noqa: E402
from tests.test_fix_loop import FIXED, RecordingPublish, to_loop, validated  # noqa: E402
from tests.test_orchestrator import fake_diagnose, fake_localize, fake_patch, result_for  # noqa: E402

FILES = [{"path": "deploy/deployment.yaml", "content": FIXED}]


@pytest.fixture
def database(monkeypatch):
    import psycopg

    monkeypatch.setenv("RAPHAEL_DATABASE_URL", DB_URL)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_DISPATCH_STATE", "supabase")
    monkeypatch.setenv("RAPHAEL_FIX_LOOP", "connector")
    monkeypatch.setenv(fix_loop.ENCRYPTION_KEY_ENV, base64.b64encode(os.urandom(32)).decode())
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("TRUNCATE raphael_core.runs, raphael_core.decisions, raphael_core.raw_events, "
                     "raphael_core.final_patches RESTART IDENTITY")

    def rows(sql: str, *params):
        with psycopg.connect(DB_URL, autocommit=True) as conn:
            return conn.execute(sql, params).fetchall()

    return rows


def test_round_trip_stores_only_ciphertext(database):
    store = fix_loop.SupabaseFinalPatchStore()
    store.save("run-1", FILES)
    assert store.load("run-1") == FILES
    assert store.load("absent") is None
    ((key_id, nonce, ciphertext, digest),) = database(
        "SELECT key_id, nonce, ciphertext, digest FROM raphael_core.final_patches WHERE run_id = %s", "run-1")
    assert len(bytes(nonce)) == 12 and digest == fix_loop.patch_digest(FILES)
    assert b"port: 8080" not in bytes(ciphertext) and b"deploy/" not in bytes(ciphertext)
    assert len(key_id) == 16 and key_id not in os.environ[fix_loop.ENCRYPTION_KEY_ENV]


def test_wrong_key_tampering_and_row_swaps_are_refused(database, monkeypatch):
    store = fix_loop.SupabaseFinalPatchStore()
    store.save("run-a", FILES)
    store.save("run-b", [{"path": "deploy/other.yaml", "content": "b: 2\n"}])

    database("UPDATE raphael_core.final_patches SET ciphertext = set_byte(ciphertext, 0, get_byte(ciphertext, 0) # 1) "
             "WHERE run_id = %s RETURNING run_id", "run-a")
    with pytest.raises(fix_loop.FinalPatchUnavailable):
        store.load("run-a")

    # The run id is bound as associated data: another run's ciphertext cannot be replayed here.
    database("UPDATE raphael_core.final_patches AS t SET nonce = s.nonce, ciphertext = s.ciphertext "
             "FROM raphael_core.final_patches AS s WHERE t.run_id = 'run-a' AND s.run_id = 'run-b' RETURNING t.run_id")
    with pytest.raises(fix_loop.FinalPatchUnavailable):
        store.load("run-a")

    monkeypatch.setenv(fix_loop.ENCRYPTION_KEY_ENV, base64.b64encode(os.urandom(32)).decode())
    with pytest.raises(fix_loop.FinalPatchUnavailable):
        store.load("run-b")


def test_validated_patch_crosses_instances_without_entering_run_state(database):
    publish = RecordingPublish()

    def instance() -> Orchestrator:
        return Orchestrator(hooks=AgentHooks(diagnose=fake_diagnose, localize=fake_localize, patch=fake_patch, publish=publish))

    a, b, c = instance(), instance(), instance()
    assert isinstance(a.final_patch_store, fix_loop.SupabaseFinalPatchStore)
    job, action = to_loop(a)
    job_id = job["payload"]["job_id"]
    finalize = b.receive_result(result_for(action, result=validated()))["messages"][0]
    assert finalize["payload"]["verb"] == "finalize_result"

    ((payload,),) = database("SELECT payload FROM raphael_core.runs WHERE run_id = %s", job_id)
    assert FIXED not in json.dumps(payload) and not payload["dispatch"].get("patch_payloads_omitted")

    terminal = c.receive_result(result_for(finalize))["messages"][0]
    assert terminal["payload"]["final_status"] == "fix_finalized"
    assert publish.seen[0][-1]["files"][0]["content"] == FIXED
    ((payload,),) = database("SELECT payload FROM raphael_core.runs WHERE run_id = %s", job_id)
    assert FIXED not in json.dumps(payload)
