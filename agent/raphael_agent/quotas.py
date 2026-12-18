"""Per-tenant and per-IP rate limits, and the daily run quota.

Fixed windows keep one counter row per bucket, so state stays small. In Vercel
mode (``RAPHAEL_AGENT_STORE=supabase``) the counters live in ``raphael_core.kv``
and are updated under a row lock (the same pattern as the GitHub command rate
limiter), so every serverless instance shares one count. Without Supabase the
counters are in memory, which is correct for a single local process only.

Enforcement is on under the production profile and off elsewhere, so local and
dev paths are unchanged. ``RAPHAEL_RATE_LIMITS=1`` forces it on, ``=0`` off.
Every limit is an env variable; unparsable or non-positive values fall back to
the default so a typo can never lock everyone out.
"""

from __future__ import annotations

import math
import os
import threading
import time
from typing import Any, Callable

from raphael_agent.identity import db_only

NAMESPACE = "rate_limit"

# rule -> (env variable, default limit, window seconds)
RULES: dict[str, tuple[str, int, int]] = {
    "webhook_ip": ("RAPHAEL_RATE_WEBHOOK_PER_IP_PER_MIN", 300, 60),
    "webhook_tenant": ("RAPHAEL_RATE_WEBHOOK_PER_TENANT_PER_MIN", 120, 60),
    "runs_create": ("RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN", 20, 60),
    "run_action": ("RAPHAEL_RATE_ACTIONS_PER_TENANT_PER_MIN", 30, 60),
    "connector_create": ("RAPHAEL_RATE_CONNECTORS_PER_TENANT_PER_HOUR", 10, 3600),
    "tenant_delete": ("RAPHAEL_RATE_DELETIONS_PER_TENANT_PER_HOUR", 3, 3600),
    "runs_daily": ("RAPHAEL_QUOTA_RUNS_PER_TENANT_PER_DAY", 100, 86400),
}


class RateLimited(Exception):
    """A limit was hit; the HTTP layer maps it to 429 with ``Retry-After``."""

    def __init__(self, rule: str, retry_after: int) -> None:
        self.rule = rule
        self.retry_after = max(1, int(retry_after))
        self.code = "rate_limited"
        self.status = 429
        self.message = (
            "daily run quota reached for this tenant"
            if rule == "runs_daily"
            else "too many requests; retry later"
        )
        super().__init__(self.message)


def enabled() -> bool:
    raw = os.environ.get("RAPHAEL_RATE_LIMITS", "").strip().lower()
    if raw in {"0", "off", "false", "no"}:
        return False
    if raw in {"1", "on", "true", "yes"}:
        return True
    return db_only()


def limit_for(rule: str) -> tuple[int, int]:
    env_name, default, window = RULES[rule]
    try:
        value = int(os.environ.get(env_name, "").strip())
    except ValueError:
        value = default
    return (value if value > 0 else default), window


class MemoryBackend:
    """Single-process counters (local development and tests)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, int]] = {}

    def update(self, bucket: str, step: Callable[[Any], tuple[Any, Any]]) -> Any:
        with self._lock:
            value, result = step(self._data.get(bucket))
            self._data[bucket] = value
            return result


class SupabaseBackend:
    """Counters shared by every instance, in ``raphael_core.kv`` under a row lock."""

    def update(self, bucket: str, step: Callable[[Any], tuple[Any, Any]]) -> Any:
        from raphael_agent.store.supabase_kv import kv_update

        return kv_update(NAMESPACE, bucket, step)


_MEMORY = MemoryBackend()


def default_backend() -> Any:
    from raphael_agent.store.supabase_kv import writers_enabled

    return SupabaseBackend() if writers_enabled() else _MEMORY


class RateLimiter:
    def __init__(self, backend: Any = None, *, now_fn: Callable[[], float] = time.time) -> None:
        self.backend = backend if backend is not None else default_backend()
        self.now_fn = now_fn

    def hit(self, rule: str, subject: str) -> None:
        """Count one event for ``subject``; raise ``RateLimited`` once the window is full."""
        limit, window = limit_for(rule)
        now = self.now_fn()
        index = int(now // window)
        retry_after = math.ceil((index + 1) * window - now)

        def step(current: Any) -> tuple[Any, bool]:
            count = current["n"] if isinstance(current, dict) and current.get("w") == index else 0
            if count >= limit:
                return {"w": index, "n": count}, False
            return {"w": index, "n": count + 1}, True

        if not self.backend.update(f"{rule}|{subject}"[:1024], step):
            raise RateLimited(rule, retry_after)


def enforce(rule: str, subject: str | None) -> None:
    """Gate one request or run; a no-op unless enforcement is on."""
    if subject and enabled():
        RateLimiter().hit(rule, subject)


def consume_run_quota(tenant_id: str | None) -> None:
    """Count one new run against the tenant's daily cap (called once a run is accepted)."""
    enforce("runs_daily", tenant_id)


def prune_counters() -> int:
    """Delete counter rows idle for two days (every window is at most one day); Supabase only."""
    from raphael_agent.store.supabase_db import transaction

    with transaction() as conn:
        cursor = conn.execute(
            "DELETE FROM raphael_core.kv WHERE namespace = %s AND updated_at < now() - interval '2 days'",
            (NAMESPACE,),
        )
        return cursor.rowcount
