"""Supabase (Postgres) run store for Vercel mode.

Same caller-facing methods as RunStore. Nothing touches the filesystem: Vercel's
working directory is read-only and instances share no disk.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Iterator

from raphael_agent.store.patch_content import durable_run_record
from raphael_agent.store.run_store import RunStore
from raphael_agent.store.supabase_db import jsonb, transaction


class SupabaseRunStore(RunStore):
    """Postgres-backed RunStore; find_by_fingerprint and count_active are inherited."""

    def __init__(self) -> None:
        # Deliberately skips RunStore.__init__, which creates local directories.
        self.root = None
        self._lock = threading.RLock()

    def save_run(self, run: dict[str, Any]) -> None:
        record = durable_run_record(run)
        with transaction() as conn:
            conn.execute(
                """INSERT INTO runs (run_id, fingerprint, tenant_id, status, updated_at, payload)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (run_id) DO UPDATE SET
                     fingerprint = excluded.fingerprint, tenant_id = excluded.tenant_id,
                     status = excluded.status, updated_at = excluded.updated_at,
                     payload = excluded.payload, stored_at = now()""",
                (
                    record["run_id"],
                    record.get("failure_fingerprint"),
                    record.get("tenant_id"),
                    record.get("status"),
                    record.get("updated_at"),
                    jsonb(record),
                ),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with transaction() as conn:
            row = conn.execute("SELECT payload FROM runs WHERE run_id = %s", (run_id,)).fetchone()
        return None if row is None else row["payload"]

    def iter_runs(self) -> Iterator[dict[str, Any]]:
        with transaction() as conn:
            rows = conn.execute("SELECT payload FROM runs ORDER BY updated_at ASC NULLS FIRST, run_id ASC").fetchall()
        for row in rows:
            yield row["payload"]

    def save_raw_event(self, event_id: str, payload: dict[str, Any] | bytes | str) -> str:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in event_id)[:120]
        if isinstance(payload, (bytes, bytearray)):
            content = bytes(payload)
        elif isinstance(payload, str):
            content = payload.encode("utf-8")
        else:
            content = (json.dumps(payload, indent=2, default=str) + "\n").encode("utf-8")
        with transaction() as conn:
            conn.execute(
                """INSERT INTO raw_events (event_id, content) VALUES (%s, %s)
                   ON CONFLICT (event_id) DO UPDATE SET content = excluded.content, stored_at = now()""",
                (safe, content),
            )
        return f"supabase:raphael_core.raw_events/{safe}"

    def append_decision(self, decision: dict[str, Any]) -> None:
        with transaction() as conn:
            conn.execute(
                "INSERT INTO decisions (decided_at, payload) VALUES (%s, %s)",
                (decision.get("decided_at"), jsonb(decision)),
            )
