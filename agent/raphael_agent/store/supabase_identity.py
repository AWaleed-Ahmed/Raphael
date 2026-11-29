"""Supabase (Postgres) identity store for Vercel mode.

``SupabaseIdentityStore`` reuses every IdentityStore method and its SQL unchanged.
It only replaces ``_connect`` with a thin adapter that behaves like the
sqlite3 connection those methods expect:
- ``?`` placeholders become ``%s``;
- ``INSERT OR IGNORE`` becomes ``ON CONFLICT DO NOTHING``;
- ``with conn:`` is one transaction (commit or rollback; it does not close);
- statements outside it each run as their own short transaction.

Every transaction sets the ``raphael_core`` search path.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from raphael_agent.identity import IdentityStore
from raphael_agent.store.supabase_db import SEARCH_PATH, connect

_INSERT_OR_IGNORE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", re.IGNORECASE)


def translate(sql: str) -> str:
    """Rewrite the identity store's SQLite dialect for Postgres."""
    converted = sql.replace("?", "%s")
    if _INSERT_OR_IGNORE.match(converted):
        converted = _INSERT_OR_IGNORE.sub("INSERT INTO ", converted, count=1).rstrip().rstrip(";")
        converted += " ON CONFLICT DO NOTHING"
    return converted


class _PostgresCompatConnection:
    def __init__(self) -> None:
        self._conn = connect()
        self._transaction: Any | None = None

    def _begin(self) -> Any:
        transaction = self._conn.transaction()
        transaction.__enter__()
        self._conn.execute(f"SET LOCAL search_path TO {SEARCH_PATH}")
        return transaction

    def _run(self, call) -> Any:
        if self._transaction is not None:
            return call()
        transaction = self._begin()
        try:
            result = call()
        except BaseException as error:
            transaction.__exit__(type(error), error, error.__traceback__)
            raise
        transaction.__exit__(None, None, None)
        return result

    def execute(self, sql: str, params: Iterable[Any] = ()) -> Any:
        return self._run(lambda: self._conn.execute(translate(sql), tuple(params)))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> Any:
        def call() -> Any:
            cursor = self._conn.cursor()
            cursor.executemany(translate(sql), [tuple(row) for row in rows])
            return cursor

        return self._run(call)

    def __enter__(self) -> "_PostgresCompatConnection":
        self._transaction = self._begin()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        transaction, self._transaction = self._transaction, None
        transaction.__exit__(exc_type, exc, tb)
        return False

    def close(self) -> None:
        self._conn.close()


class SupabaseIdentityStore(IdentityStore):
    """IdentityStore over Postgres; the database always exists (migrations create it)."""

    def __init__(self) -> None:
        self.path = None

    def _connect(self, *, create: bool) -> _PostgresCompatConnection:  # type: ignore[override]
        return _PostgresCompatConnection()
