"""Orchestrator state shared across serverless instances (Vercel mode, phase 3).

The orchestrator serializes every state transition with ``@state_transaction``
(a process-wide RLock), keeps live jobs in ``self.jobs`` and persists every change
through ``_save``. ``SharedStateLock`` keeps exactly that model and only changes
what the lock is, so no orchestrator method changes:

- the outermost entry opens a database transaction and takes a Postgres
  transaction-scoped advisory lock, which serializes all instances like the
  RLock serializes threads;
- it then refreshes ``self.jobs`` from the store. A cached job is kept only while
  its ``updated_at`` still matches the database (so this instance's in-memory
  patch payloads survive); anything another instance advanced is reloaded, and
  jobs finished elsewhere are dropped;
- reloaded jobs go through the same fail-closed rules as ``rehydrate`` (expired
  lease, lost patch context), and expired leases are reaped on every
  transaction, so no background reaper is needed;
- exit commits. Every ``_save`` inside the method joins the same transaction.

Selected with RAPHAEL_DISPATCH_STATE=supabase (requires RAPHAEL_DATABASE_URL).
"""

from __future__ import annotations

import os
import threading
from datetime import timezone
from typing import Any

# Fixed advisory-lock key for orchestrator transitions (ASCII "RAPHAEL").
ORCHESTRATOR_LOCK_KEY = 0x5241504841454C


def shared_state_enabled() -> bool:
    return os.environ.get("RAPHAEL_DISPATCH_STATE", "").strip().lower() == "supabase"


class SharedStateLock:
    """Re-entrant drop-in for the orchestrator's RLock, backed by Postgres."""

    def __init__(self, orchestrator: Any) -> None:
        self._orchestrator = orchestrator
        self._local = threading.RLock()
        self._depth = 0
        self._transaction: Any | None = None

    def __enter__(self) -> "SharedStateLock":
        from raphael_agent.store.supabase_db import transaction

        self._local.acquire()
        self._depth += 1
        if self._depth == 1:
            context = transaction()
            try:
                conn = context.__enter__()
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (ORCHESTRATOR_LOCK_KEY,))
                self._refresh()
            except BaseException as error:
                context.__exit__(type(error), error, error.__traceback__)
                self._depth -= 1
                self._local.release()
                raise
            self._transaction = context
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            if self._depth == 1 and self._transaction is not None:
                context, self._transaction = self._transaction, None
                context.__exit__(exc_type, exc, tb)
        finally:
            self._depth -= 1
            self._local.release()
        return False

    def _refresh(self) -> None:
        orch = self._orchestrator
        now = orch.clock().astimezone(timezone.utc)
        active = {
            state["run_id"]: state
            for state in orch.store.iter_runs()
            if orch._is_active_dispatch_state(state)
        }
        for job_id in list(orch.jobs):
            cached, stored = orch.jobs[job_id], active.get(job_id)
            if stored is None or stored.get("updated_at") != cached.get("updated_at"):
                del orch.jobs[job_id]
        for job_id, state in active.items():
            if job_id in orch.jobs:
                continue
            if orch._lease_is_expired(state, now):
                orch._expire_lease(state)
                continue
            if state["dispatch"].get("patch_payloads_omitted"):
                orch._lost_patch_context(state)
                continue
            orch.jobs[job_id] = state
        # Request-driven reaping of cached jobs whose lease lapsed meanwhile.
        orch.reap_expired()
