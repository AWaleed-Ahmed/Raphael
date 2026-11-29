"""Postgres connections for Vercel mode (docs/vercel-supabase-plan-2026-11-29.md).

Connects to Supabase through the transaction pooler (RAPHAEL_DATABASE_URL). Every
statement runs inside an explicit transaction that sets the search path with
``SET LOCAL``, because session state does not survive between transactions under
transaction pooling. Prepared statements are disabled for the same reason.

``transaction()`` joins an enclosing transaction when one is bound, so a caller
(the orchestrator, from phase 3) can run several store calls atomically.
"""

from __future__ import annotations

import contextvars
import os
from contextlib import contextmanager
from typing import Any, Iterator

SEARCH_PATH = "raphael_core, public"

_bound: contextvars.ContextVar[Any | None] = contextvars.ContextVar("raphael_core_db_conn", default=None)


def database_url() -> str:
    url = os.environ.get("RAPHAEL_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("RAPHAEL_DATABASE_URL is required for Supabase-backed stores")
    return url


def connect() -> Any:
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(
        database_url(),
        autocommit=True,
        row_factory=dict_row,
        prepare_threshold=None,
        connect_timeout=10,
    )


@contextmanager
def transaction() -> Iterator[Any]:
    """Yield a connection inside a transaction; commit on success, roll back on error."""
    bound = _bound.get()
    if bound is not None:
        yield bound
        return
    conn = connect()
    try:
        with conn.transaction():
            conn.execute(f"SET LOCAL search_path TO {SEARCH_PATH}")
            token = _bound.set(conn)
            try:
                yield conn
            finally:
                _bound.reset(token)
    finally:
        conn.close()


def jsonb(value: Any) -> Any:
    import json

    from psycopg.types.json import Jsonb

    return Jsonb(value, dumps=lambda obj: json.dumps(obj, default=str))
