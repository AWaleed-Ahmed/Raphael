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
- reloaded jobs whose lease already expired fail closed, as in ``rehydrate``;
  jobs whose patch payloads exist only on another instance stay uncached;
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
        # Terminal messages produced while refreshing; rehydrate() and
        # reap_expired() return them so their results match single-process mode.
        self.refresh_terminals: list[dict[str, Any]] = []

    def __enter__(self) -> "SharedStateLock":
        from raphael_agent.store.supabase_db import transaction

        self._local.acquire()
        self._depth += 1
        if self._depth == 1:
            context = transaction()
            try:
                conn = context.__enter__()
                self.refresh_terminals = []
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
        stored_runs = {state["run_id"]: state for state in orch.store.iter_runs()}
        active = {
            job_id: state
            for job_id, state in stored_runs.items()
            if orch._is_active_dispatch_state(state)
        }
        for job_id in list(orch.jobs):
            cached, stored = orch.jobs[job_id], stored_runs.get(job_id)
            if stored is None:
                del orch.jobs[job_id]
            elif stored.get("updated_at") != cached.get("updated_at"):
                # Another instance advanced it: reload below if still active,
                # otherwise keep its finished row, as the single-process cache does.
                if job_id in active:
                    del orch.jobs[job_id]
                else:
                    orch.jobs[job_id] = stored
        for job_id, state in active.items():
            if job_id in orch.jobs:
                continue
            if orch._lease_is_expired(state, now):
                self.refresh_terminals.append(orch._expire_lease(state))
                continue
            loop = (state["dispatch"].get("fix_loop") or {}).get("outcome")
            if state["dispatch"].get("patch_payloads_omitted") and loop in (None, "skipped"):
                # Its patch bytes live only in the instance that issued it; leave
                # it uncached so intake()/rehydrate() apply their usual rules.
                # A connector fix-loop job never needs them: core holds no patch bytes
                # between requests, and publishing rewrites the run row with the flag
                # set mid-request, which must not make the job vanish from this instance.
                continue
            orch.jobs[job_id] = state
        # Cached jobs are reaped by reap_expired() exactly as in single-process
        # mode; calling it from every request is phase 5 (RAPHAEL_RUNTIME=vercel).
