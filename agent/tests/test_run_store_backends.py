"""Vercel mode, phase 2: one behavior contract for every RunStore backend.

JSON and SQLite always run; Supabase runs when RAPHAEL_TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import pytest

from raphael_agent.store import RunStore, SqliteRunStore, open_run_store
from tests.supabase_testdb import TEST_DATABASE_URL, query, use_test_database

BACKENDS = ["json", "sqlite", pytest.param("supabase", marks=pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="RAPHAEL_TEST_DATABASE_URL is not set"))]


@pytest.fixture(params=BACKENDS)
def store(request, tmp_path, monkeypatch):
    if request.param == "json":
        return RunStore(root=tmp_path)
    if request.param == "sqlite":
        return SqliteRunStore(root=tmp_path)
    use_test_database(monkeypatch)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    return open_run_store()


def run(run_id, *, tenant="t1", status="running", fingerprint="fp-1", updated="2026-11-29T00:00:00Z", **extra):
    return {"run_id": run_id, "tenant_id": tenant, "status": status, "failure_fingerprint": fingerprint,
            "updated_at": updated, "repository": {"owner": "o", "name": "r"}, **extra}


def test_save_get_round_trip_and_missing(store):
    store.save_run(run("r-1", note="hello"))
    assert store.get_run("r-1")["note"] == "hello"
    assert store.get_run("absent") is None


def test_save_is_an_upsert(store):
    store.save_run(run("r-1", status="pending"))
    store.save_run(run("r-1", status="escalated"))
    assert store.get_run("r-1")["status"] == "escalated"
    assert [r["run_id"] for r in store.list_runs()] == ["r-1"]


def test_durable_records_never_keep_rendered_files(store):
    store.save_run(run("r-1", rendered_files=[{"path": "a.yaml", "content": "secret: x"}]))
    assert "rendered_files" not in store.get_run("r-1")


def test_iter_and_list_runs_return_everything(store):
    for n in range(3):
        store.save_run(run(f"r-{n}", updated=f"2026-11-29T00:00:0{n}Z"))
    assert sorted(r["run_id"] for r in store.iter_runs()) == ["r-0", "r-1", "r-2"]
    assert len(store.list_runs()) == 3


def test_find_by_fingerprint_returns_newest_matching(store):
    store.save_run(run("old", updated="2026-11-29T00:00:01Z"))
    store.save_run(run("new", updated="2026-11-29T00:00:09Z"))
    store.save_run(run("other", fingerprint="fp-2", updated="2026-11-29T00:00:10Z"))
    store.save_run(run("closed", status="escalated", updated="2026-11-29T00:00:11Z"))
    assert store.find_by_fingerprint("fp-1")["run_id"] == "closed"
    assert store.find_by_fingerprint("fp-1", statuses={"running"})["run_id"] == "new"
    assert store.find_by_fingerprint("absent") is None


def test_count_active_counts_this_tenant_without_dispatch_jobs(store):
    store.save_run(run("a", status="pending"))
    store.save_run(run("b", status="running"))
    store.save_run(run("c", status="running", dispatch_job_id="job-1"))
    store.save_run(run("d", status="escalated"))
    store.save_run(run("e", tenant="t2", status="running"))
    assert store.count_active("t1") == 2


@pytest.mark.parametrize("payload", [b"\x00\x01bytes", "text body", {"kind": "dict"}])
def test_save_raw_event_accepts_every_payload_type(store, payload):
    reference = store.save_raw_event("event/1:x", payload)
    assert isinstance(reference, str) and reference


def test_append_decision_does_not_raise(store):
    store.append_decision({"decided_at": "2026-11-29T00:00:00Z", "decision": "accepted"})


def test_supabase_backend_writes_rows_not_files(tmp_path, monkeypatch):
    if not TEST_DATABASE_URL:
        pytest.skip("RAPHAEL_TEST_DATABASE_URL is not set")
    use_test_database(monkeypatch)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path / "must-not-exist"))
    store = open_run_store()
    store.save_run(run("r-1"))
    store.save_raw_event("e-1", {"a": 1})
    store.append_decision({"decided_at": "x"})
    assert not (tmp_path / "must-not-exist").exists()
    assert query("SELECT count(*) FROM raphael_core.runs")[0][0] == 1
    assert query("SELECT count(*) FROM raphael_core.raw_events")[0][0] == 1
    assert query("SELECT count(*) FROM raphael_core.decisions")[0][0] == 1
