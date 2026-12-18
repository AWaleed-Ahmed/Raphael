"""Authenticated keep-alive for the free Supabase project (Vercel mode, phase 5).

A free Supabase project pauses after a week without activity. The daily Vercel
cron calls GET /v1/internal/keepalive with ``Authorization: Bearer $CRON_SECRET``;
this runs one query against the database, then the retention job
(RAPHAEL_RETENTION_DAYS, default 90; 0 disables) drops old runs and evidence. Without CRON_SECRET configured the
endpoint is closed (503), so it can never be an unauthenticated database probe.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os

from starlette.requests import Request
from starlette.responses import JSONResponse

PATH = "/v1/internal/keepalive"


def _authorized(request: Request) -> bool | None:
    secret = os.environ.get("CRON_SECRET", "").strip()
    if not secret:
        return None
    supplied = request.headers.get("authorization", "")
    return hmac.compare_digest(supplied.encode(), f"Bearer {secret}".encode())


def _retention() -> dict[str, int]:
    from raphael_agent.tenant_data import purge_expired

    return purge_expired()


def _ping() -> None:
    from raphael_agent.store.supabase_db import transaction

    with transaction() as conn:
        conn.execute("SELECT 1").fetchone()


async def keepalive(request: Request) -> JSONResponse:
    authorized = _authorized(request)
    if authorized is None:
        return JSONResponse({"ok": False, "error": "keep-alive is not configured"}, status_code=503)
    if not authorized:
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    try:
        await asyncio.to_thread(_ping)
    except Exception:  # noqa: BLE001 - never echo connection details
        return JSONResponse({"ok": False, "error": "database unavailable"}, status_code=503)
    # Retention rides on the daily cron. A failure here never fails the keep-alive:
    # the database is reachable, which is what the cron exists to prove.
    try:
        purged = await asyncio.to_thread(_retention)
    except Exception as exc:  # noqa: BLE001 - log the type only, never connection details
        logging.getLogger(__name__).error("retention failed: %s", type(exc).__name__)
        return JSONResponse({"ok": True, "retention": "failed"})
    return JSONResponse({"ok": True, "retention": purged})
