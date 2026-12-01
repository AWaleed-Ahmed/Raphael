"""Generic Supabase tables for the remaining writers (Vercel mode, phase 4).

``raphael_core.events`` holds append-only streams (feedback, telemetry, interface
actions); ``raphael_core.kv`` holds small namespaced documents (command
idempotency and rate limits, check-run and terminal-comment sidecars, the
learning snapshot, healthy catalog entries). ``kv_update`` locks one row so
concurrent serverless instances cannot lose each other's updates.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Iterator, TypeVar

from raphael_agent.store.supabase_db import jsonb, transaction

T = TypeVar("T")


def writers_enabled() -> bool:
    """Vercel mode: the remaining writers use Supabase instead of the data directory."""
    return os.environ.get("RAPHAEL_AGENT_STORE", "").strip().lower() == "supabase"


def store_is_supabase(store: Any) -> bool:
    """Sidecars that live next to a run store follow that store's backend."""
    from raphael_agent.store.supabase_run_store import SupabaseRunStore

    return isinstance(store, SupabaseRunStore)


def append_event(stream: str, payload: dict[str, Any]) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO raphael_core.events (stream, payload) VALUES (%s, %s)",
            (stream, jsonb(payload)),
        )


def iter_events(stream: str, *, contains: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
    """Events of one stream in insertion order, optionally filtered by ``payload @> contains``."""
    with transaction() as conn:
        if contains:
            rows = conn.execute(
                "SELECT payload FROM raphael_core.events WHERE stream = %s AND payload @> %s ORDER BY id",
                (stream, jsonb(contains)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT payload FROM raphael_core.events WHERE stream = %s ORDER BY id", (stream,)
            ).fetchall()
    for row in rows:
        yield row["payload"]


def kv_get(namespace: str, key: str) -> Any | None:
    with transaction() as conn:
        row = conn.execute(
            "SELECT value FROM raphael_core.kv WHERE namespace = %s AND key = %s", (namespace, key)
        ).fetchone()
    return row["value"] if row else None


def kv_put(namespace: str, key: str, value: Any) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO raphael_core.kv (namespace, key, value) VALUES (%s, %s, %s) "
            "ON CONFLICT (namespace, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
            (namespace, key, jsonb(value)),
        )


def kv_update(namespace: str, key: str, update: Callable[[Any | None], tuple[Any, T]]) -> T:
    """Atomically replace one value: ``update(current) -> (new_value, result)``."""
    with transaction() as conn:
        conn.execute(
            "INSERT INTO raphael_core.kv (namespace, key, value) VALUES (%s, %s, 'null'::jsonb) "
            "ON CONFLICT (namespace, key) DO NOTHING",
            (namespace, key),
        )
        row = conn.execute(
            "SELECT value FROM raphael_core.kv WHERE namespace = %s AND key = %s FOR UPDATE",
            (namespace, key),
        ).fetchone()
        value, result = update(row["value"] if row else None)
        conn.execute(
            "UPDATE raphael_core.kv SET value = %s, updated_at = now() WHERE namespace = %s AND key = %s",
            (jsonb(value), namespace, key),
        )
    return result
