"""Vercel entry point for raphael-core (Vercel mode, phase 5).

Vercel's Python runtime serves the ASGI ``app`` exported here. It is the same
combined agent + dispatch application as ``run.py``, plus the authenticated
keep-alive route used by the daily cron in ``vercel.json``. Configure the
deployment with the Vercel-mode switches (docs/vercel-supabase-plan-2026-11-29.md):
RAPHAEL_RUNTIME=vercel, RAPHAEL_AGENT_STORE=supabase, RAPHAEL_IDENTITY_STORE=supabase,
RAPHAEL_DISPATCH_STATE=supabase, RAPHAEL_DATABASE_URL and CRON_SECRET.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from run import create_app  # noqa: E402  (run.py adds agent/ and dispatch/ to sys.path)


def create_vercel_app():
    from starlette.routing import Route

    from raphael_dispatch.keepalive import PATH, keepalive

    application = create_app()
    application.router.routes.append(Route(PATH, keepalive, methods=["GET"]))
    return application


app = create_vercel_app()
