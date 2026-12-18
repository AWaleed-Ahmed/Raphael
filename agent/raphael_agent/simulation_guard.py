"""Refuse simulated execution in the production profile (``RAPHAEL_AUTH_SOURCE=db``).

The recorded-stub sandbox mode replays a canned recording and the mock cluster backend
runs no real cluster. Both are for local development and tests. In production a user's
run must never look validated by either, so the run fails closed with
``simulated_sandbox_refused`` instead of pretending a sandbox ran.
"""

from __future__ import annotations

from raphael_agent.identity import db_only

ERROR_CODE = "simulated_sandbox_refused"
SIMULATED_SANDBOX_MODES = frozenset({"recorded_stub"})
SIMULATED_CLUSTER_BACKENDS = frozenset({"mock"})


def simulation_refusal(*, mode: object = None, backend: object = None) -> str | None:
    """A message when the production profile must refuse this mode or backend, else None."""
    if not db_only():
        return None
    if str(mode or "") in SIMULATED_SANDBOX_MODES:
        return f"sandbox mode {mode!r} replays a recording and is not allowed in production"
    if str(backend or "") in SIMULATED_CLUSTER_BACKENDS:
        return f"cluster backend {backend!r} runs no real cluster and is not allowed in production"
    return None
