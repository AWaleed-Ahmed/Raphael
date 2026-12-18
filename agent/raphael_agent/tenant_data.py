"""Tenant data deletion and retention.

``delete_tenant_data`` removes everything stored for one tenant: runs, their
evidence (raw events, ingest decisions, validated patches, check-run and comment
sidecars), feedback and interface-action events, connectors, session grants and
the sessions that existed only for it. It runs for an operator's deletion request
and when the GitHub App installation is deleted.

``purge_expired`` is the retention job: runs and evidence untouched for more than
``RAPHAEL_RETENTION_DAYS`` (default 90) are dropped. The daily keep-alive cron
calls it.

Supabase mode deletes in one database transaction. The local file and SQLite
stores are handled for development; local sidecars that hold no tenant data
(learning snapshot, healthy catalog) are left alone in both modes.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

DEFAULT_RETENTION_DAYS = 90


def retention_days() -> int:
    """Configured retention in days; 0 disables the job. Bad values fall back to the default."""
    raw = os.environ.get("RAPHAEL_RETENTION_DAYS", "").strip()
    if not raw:
        return DEFAULT_RETENTION_DAYS
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_RETENTION_DAYS


def _safe_event_name(event_id: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(event_id))[:120]


def _repo_name(repo: Any) -> str | None:
    if isinstance(repo, dict) and repo.get("owner") and repo.get("name"):
        return f"{repo['owner']}/{repo['name']}".lower()
    return None


# Supabase backend.

_CHILD_KV = ("check_runs", "terminal_comments")


def _delete_runs_supabase(conn: Any, run_ids: list[str], repos: list[str]) -> dict[str, int]:
    """Delete the given runs and every evidence row that points at them."""
    counts: dict[str, int] = {}
    ids = list(run_ids)
    repos = [repo.lower() for repo in repos]
    runs = conn.execute(
        "SELECT payload FROM runs WHERE run_id = ANY(%s::text[])", (ids,)
    ).fetchall()
    event_ids: set[str] = set()
    for row in runs:
        trigger = (row["payload"] or {}).get("trigger") or {}
        for key in ("event_id",):
            if trigger.get(key):
                event_ids.add(str(trigger[key]))
        raw_ref = str(trigger.get("raw_ref") or "")
        if raw_ref.startswith("supabase:raphael_core.raw_events/"):
            event_ids.add(raw_ref.rsplit("/", 1)[-1])
    decision_rows = conn.execute(
        """SELECT id, payload->>'event_id' AS event_id FROM decisions
           WHERE payload->>'run_id' = ANY(%s::text[])
              OR payload->>'existing_run_id' = ANY(%s::text[])
              OR payload->>'event_id' = ANY(%s::text[])
              OR lower((payload->'repository'->>'owner') || '/' || (payload->'repository'->>'name')) = ANY(%s::text[])""",
        (ids, ids, sorted(event_ids), repos),
    ).fetchall()
    for row in decision_rows:
        if row["event_id"]:
            event_ids.add(row["event_id"])
    raw_names = sorted({_safe_event_name(event_id) for event_id in event_ids})
    counts["decisions"] = conn.execute(
        "DELETE FROM decisions WHERE id = ANY(%s::bigint[])", ([row["id"] for row in decision_rows],)
    ).rowcount
    counts["raw_events"] = conn.execute(
        "DELETE FROM raw_events WHERE event_id = ANY(%s::text[])", (raw_names,)
    ).rowcount
    counts["final_patches"] = conn.execute(
        "DELETE FROM final_patches WHERE run_id = ANY(%s::text[])", (ids,)
    ).rowcount
    counts["events"] = conn.execute(
        """DELETE FROM events
           WHERE payload->>'run_id' = ANY(%s::text[])
              OR payload->'result'->>'run_id' = ANY(%s::text[])
              OR (stream = 'feedback'
                  AND lower((payload->'repository'->>'owner') || '/' || (payload->'repository'->>'name')) = ANY(%s::text[]))""",
        (ids, ids, repos),
    ).rowcount
    counts["kv"] = conn.execute(
        """DELETE FROM kv
           WHERE (namespace = ANY(%s::text[]) AND key = ANY(%s::text[]))
              OR (namespace = 'github_command_idempotency' AND value->>'run_id' = ANY(%s::text[]))
              OR (namespace = 'github_command_rate' AND lower(split_part(key, '|', 1)) = ANY(%s::text[]))""",
        (list(_CHILD_KV), ids, ids, repos),
    ).rowcount
    counts["runs"] = conn.execute("DELETE FROM runs WHERE run_id = ANY(%s::text[])", (ids,)).rowcount
    return counts


def _merge(into: dict[str, int], more: dict[str, int]) -> None:
    for key, value in more.items():
        into[key] = into.get(key, 0) + int(value)


def _delete_tenant_supabase(tenant_id: str, identity: Any) -> dict[str, int]:
    from raphael_agent.store.supabase_db import transaction

    with transaction() as conn:
        run_ids = [
            row["run_id"]
            for row in conn.execute("SELECT run_id FROM runs WHERE tenant_id = %s", (tenant_id,)).fetchall()
        ]
        repos = [
            row["repo_full_name"]
            for row in conn.execute(
                "SELECT repo_full_name FROM tenant_repos WHERE tenant_id = %s", (tenant_id,)
            ).fetchall()
        ]
        counts = _delete_runs_supabase(conn, run_ids, repos)
    return counts


def _purge_supabase(days: int, identity: Any) -> dict[str, int]:
    from raphael_agent.quotas import prune_counters
    from raphael_agent.store.supabase_db import transaction

    counts: dict[str, int] = {}
    with transaction() as conn:
        cutoff = "now() - make_interval(days => %s)"
        run_ids = [
            row["run_id"]
            for row in conn.execute(
                f"SELECT run_id FROM runs WHERE stored_at < {cutoff}", (days,)
            ).fetchall()
        ]
        if run_ids:
            _merge(counts, _delete_runs_supabase(conn, run_ids, []))
        # Evidence that no run points at any more (rejected events, old streams).
        for table, column in (("raw_events", "stored_at"), ("decisions", "stored_at"), ("events", "created_at")):
            counts[table] = counts.get(table, 0) + conn.execute(
                f"DELETE FROM {table} WHERE {column} < {cutoff}", (days,)
            ).rowcount
        counts["kv"] = counts.get("kv", 0) + conn.execute(
            f"""DELETE FROM kv WHERE updated_at < {cutoff}
                AND namespace = ANY(%s::text[])""",
            (days, [*_CHILD_KV, "github_command_idempotency", "github_command_rate"]),
        ).rowcount
    counts["rate_counters"] = prune_counters()
    counts.update(identity.purge_expired_sessions(days))
    return counts


# Local (file, SQLite) backend, for development.


def _filter_jsonl(path: Path | None, drop: Callable[[dict[str, Any]], bool]) -> int:
    if path is None or not path.is_file():
        return 0
    kept, dropped = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            kept.append(line)
            continue
        if isinstance(row, dict) and drop(row):
            dropped += 1
        else:
            kept.append(line)
    path.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
    return dropped


def _filter_sidecar(path: Path, ids: set[str]) -> int:
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict):
        return 0
    kept = {key: value for key, value in data.items() if key not in ids}
    path.write_text(json.dumps(kept, indent=2) + "\n", encoding="utf-8")
    return len(data) - len(kept)


def _delete_runs_local(store: Any, runs: list[dict[str, Any]], repos: list[str]) -> dict[str, int]:
    import sqlite3

    root = Path(store.root).resolve()
    ids = {run["run_id"] for run in runs}
    repos_set = {repo.lower() for repo in repos}
    counts = {"runs": 0, "raw_events": 0, "decisions": 0, "events": 0, "kv": 0}
    event_ids: set[str] = set()
    for run in runs:
        trigger = run.get("trigger") or {}
        if trigger.get("event_id"):
            event_ids.add(str(trigger["event_id"]))
        path = store._run_path(run["run_id"])
        if path.is_file():
            path.unlink()
            counts["runs"] += 1
        raw_ref = str(trigger.get("raw_ref") or "")
        if raw_ref:
            raw = Path(raw_ref)
            if raw.is_file() and root in raw.resolve().parents:
                raw.unlink()
                counts["raw_events"] += 1
    db_path = getattr(store, "db_path", None)
    if db_path is not None and Path(db_path).is_file():
        with sqlite3.connect(str(db_path)) as conn:
            for run_id in ids:
                counts["runs"] += conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,)).rowcount
            rows = conn.execute("SELECT id, payload FROM decisions").fetchall()
            for row_id, payload in rows:
                decision = json.loads(payload)
                if _decision_matches(decision, ids, event_ids, repos_set):
                    counts["decisions"] += conn.execute("DELETE FROM decisions WHERE id = ?", (row_id,)).rowcount

    counts["decisions"] += _filter_jsonl(
        root / "ingest_decisions.jsonl", lambda row: _decision_matches(row, ids, event_ids, repos_set)
    )
    for name in event_ids:
        raw = root / "raw_events" / f"{_safe_event_name(name)}.json"
        if raw.is_file():
            raw.unlink()
            counts["raw_events"] += 1
    counts["events"] += _filter_jsonl(
        root / "interface_actions.jsonl", lambda row: (row.get("result") or {}).get("run_id") in ids
    )
    from raphael_agent.feedback import JsonlFeedbackRecorder, default_feedback_recorder

    recorder = default_feedback_recorder()
    if isinstance(recorder, JsonlFeedbackRecorder):
        counts["events"] += _filter_jsonl(
            recorder.path,
            lambda row: row.get("run_id") in ids or _repo_name(row.get("repository")) in repos_set,
        )
    for sidecar in ("github_check_runs.json", "github_terminal_comments.json"):
        counts["kv"] += _filter_sidecar(root / sidecar, ids)
    return counts


def _decision_matches(row: dict[str, Any], ids: set[str], event_ids: set[str], repos: set[str]) -> bool:
    return (
        row.get("run_id") in ids
        or row.get("existing_run_id") in ids
        or row.get("event_id") in event_ids
        or _repo_name(row.get("repository")) in repos
    )


def _delete_tenant_local(tenant_id: str, store: Any, identity: Any) -> dict[str, int]:
    runs = [run for run in store.iter_runs() if run.get("tenant_id") == tenant_id]
    repos = list(identity.tenant_repositories(tenant_id))
    return _delete_runs_local(store, runs, repos)


def _purge_local(days: int, store: Any, identity: Any) -> dict[str, int]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    old = [
        run
        for run in store.iter_runs()
        if str(run.get("updated_at") or run.get("created_at") or "9999") < cutoff
    ]
    counts = _delete_runs_local(store, old, []) if old else {}
    counts.update(identity.purge_expired_sessions(days))
    return counts


# Entry points.


def _supabase_mode(store: Any) -> bool:
    from raphael_agent.store.supabase_kv import store_is_supabase

    return store_is_supabase(store)


def delete_tenant_data(tenant_id: str, *, store: Any = None, identity: Any = None) -> dict[str, int]:
    """Delete everything stored for ``tenant_id``; returns counts per kind.

    Safe to repeat: a second call finds nothing and returns zeros.
    """
    from raphael_agent.identity import open_identity_store
    from raphael_agent.store import open_run_store

    store = store or open_run_store()
    identity = identity or open_identity_store()
    if _supabase_mode(store):
        counts = _delete_tenant_supabase(tenant_id, identity)
    else:
        counts = _delete_tenant_local(tenant_id, store, identity)
    counts.update({f"identity_{key}": value for key, value in identity.delete_tenant_identity(tenant_id).items()})
    return counts


def purge_expired(days: int | None = None, *, store: Any = None, identity: Any = None) -> dict[str, int]:
    """Retention job: drop runs and evidence older than ``days`` (default ``retention_days()``)."""
    from raphael_agent.identity import open_identity_store
    from raphael_agent.store import open_run_store

    days = retention_days() if days is None else days
    if days <= 0:
        return {}
    store = store or open_run_store()
    identity = identity or open_identity_store()
    if _supabase_mode(store):
        return _purge_supabase(days, identity)
    return _purge_local(days, store, identity)
