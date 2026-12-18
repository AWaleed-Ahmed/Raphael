"""Serve api/index.py (the exact ASGI app Vercel runs) under uvicorn, with HTTP tracing.

Only the transport differs from Vercel: uvicorn instead of the Vercel Python runtime.
The app, its routes, the keep-alive route and RAPHAEL_RUNTIME=vercel behaviour are the
production entry point. Configure it with the Vercel-mode environment (see .env.example).
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "dispatch"), str(ROOT / "agent")]

import uvicorn  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.responses import Response  # noqa: E402

from e2e.trace_redaction import redacted_body  # noqa: E402


class TraceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        body = await request.body()
        response = await call_next(request)
        chunks = [chunk async for chunk in response.body_iterator]
        payload = b"".join(chunks)
        with open(os.environ["E2E_TRACE_FILE"], "a", encoding="utf-8") as stream:
            stream.write(json.dumps({
                "request": {"method": request.method, "path": request.url.path, "body": redacted_body(body)},
                "response": {"status": response.status_code, "body": redacted_body(payload)},
            }) + "\n")
        return Response(payload, status_code=response.status_code, headers=dict(response.headers),
                        media_type=response.media_type)


spec = importlib.util.spec_from_file_location("raphael_vercel_entry", ROOT / "api" / "index.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
app = entry.app
app.add_middleware(TraceMiddleware)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["CORE_PORT"]), log_level="warning")
