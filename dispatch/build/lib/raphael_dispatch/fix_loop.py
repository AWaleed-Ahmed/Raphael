"""Connector-local fix loop, core side (phase 3b, contracts-v1.6.0).

With ``RAPHAEL_FIX_LOOP=connector`` the orchestrator replaces the step-by-step
patch → deploy → validate cycle with one ``propose_and_validate`` action. Ignis
proposes with the customer's model, gates, deploys, validates and retries
locally, and returns only a validated patch. Core then:

- re-applies its own patch policy to that final patch (``recheck``);
- keeps the patch bytes out of run state, in ``FinalPatchStore``: process
  memory by default, or AES-256-GCM encrypted in Supabase
  (``RAPHAEL_DISPATCH_STATE=supabase``) with a key that exists only in the
  deployment environment (``RAPHAEL_PATCH_ENCRYPTION_KEY``);
- loads it again only to publish.

Core never sends patch bytes in the action, so nothing in flight needs storing.
When the connector has no model (``unavailable``) or predates the verb, the
orchestrator falls back to today's step-by-step template flow.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from typing import Any

from raphael_agent.evidence.redaction import redact_text
from raphael_agent.patch.config import allowlist_prefixes
from raphael_agent.patch.policy import check_patch_policy, path_allowed

VERB = "propose_and_validate"

# Option A (decided 2026-11-29): hosted reasoning models get 120 s per call and
# 6 minutes in total, inside a 15-minute loop. The connector can only lower these.
PER_CALL_TIMEOUT_SECONDS = 120
TOTAL_MODEL_SECONDS = 360
LOOP_DEADLINE_SECONDS = 900
MAX_OUTPUT_TOKENS = 4096
MAX_CHANGED_FILES = 3

MUST_NOT = (
    "add, change or reveal secrets, tokens or credentials",
    "add privileged, hostNetwork, hostPID or hostPath access",
    "disable TLS, authentication, readiness or liveness probes",
    "delete files",
)

ENCRYPTION_KEY_ENV = "RAPHAEL_PATCH_ENCRYPTION_KEY"


def fix_loop_enabled() -> bool:
    return os.environ.get("RAPHAEL_FIX_LOOP", "").strip().lower() == "connector"


def _clip(text: Any, limit: int) -> str:
    redacted, _ = redact_text(str(text or ""))
    return redacted[:limit]


def _targets(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Localized lines first, then the job's narrowed location; at most 5."""
    seen: set[tuple[str, int]] = set()
    targets: list[dict[str, Any]] = []
    candidates = list(state.get("fault_candidates") or [])
    narrowed = state.get("narrowed_location") or {}
    candidates.append({"file_path": narrowed.get("file_path"), "line": narrowed.get("line_start")})
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        path = str(candidate.get("file_path") or candidate.get("path") or "").lstrip("./")
        if not path or path.startswith("/") or ".." in path.split("/"):
            continue
        try:
            line = max(1, int(candidate.get("line") or candidate.get("line_start") or 1))
        except (TypeError, ValueError):
            line = 1
        if (path, line) in seen:
            continue
        seen.add((path, line))
        targets.append({"path": path[:512], "line": line, "context_lines": 120})
        if len(targets) == 5:
            break
    return targets


def build_args(
    state: dict[str, Any],
    *,
    manifests: dict[str, Any],
    validation_plan: dict[str, Any],
    wait_seconds: int,
    max_attempts: int,
) -> dict[str, Any]:
    signature = state.get("failure_signature") or {}
    diagnosis = state.get("diagnosis") or {}
    summary = diagnosis.get("summary") or (diagnosis.get("classification") or {}).get("summary") or ""
    evidence = [
        {"evidence_id": str(item.get("evidence_id"))[:128], "summary": _clip(item.get("summary"), 600)}
        for item in (state.get("evidence") or [])
        if isinstance(item, dict) and item.get("evidence_id")
    ][-10:]
    return {
        "repository_sha": state["commit_sha"],
        "failure": {
            "failure_class": str(signature.get("class") or "unknown")[:64],
            "signature_key": str(signature.get("key") or "unknown")[:512],
            "summary": _clip(summary, 2000),
        },
        "evidence": evidence,
        "targets": _targets(state),
        "constraints": {
            "writable_path_prefixes": [prefix[:512] for prefix in allowlist_prefixes()][:20],
            "must_not": list(MUST_NOT),
            "max_changed_files": MAX_CHANGED_FILES,
        },
        "manifests": manifests,
        "wait_seconds": wait_seconds,
        "validation_plan": validation_plan,
        "budget": {
            "max_attempts": max(1, min(3, max_attempts)),
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "per_call_timeout_seconds": PER_CALL_TIMEOUT_SECONDS,
            "total_model_seconds": TOTAL_MODEL_SECONDS,
            "loop_deadline_seconds": LOOP_DEADLINE_SECONDS,
        },
    }


def recheck(files: list[dict[str, Any]], args: dict[str, Any]) -> list[dict[str, str]]:
    """Core's own gates on the connector's final patch; empty means allowed."""
    violations = check_patch_policy({"files": files})
    prefixes = tuple(args["constraints"]["writable_path_prefixes"])
    for entry in files:
        path = str(entry.get("path") or "")
        if not path_allowed(path, prefixes):
            violations.append({"rule": "writable_paths", "message": f"path not requested as writable: {path}", "path": path})
    if len(files) > int(args["constraints"]["max_changed_files"]):
        violations.append({"rule": "max_changed_files", "message": f"{len(files)} files changed"})
    return violations


def patch_digest(files: list[dict[str, Any]]) -> str:
    body = json.dumps([[f["path"], f["content"]] for f in files], separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class FinalPatchUnavailable(RuntimeError):
    """The validated patch cannot be stored or read back; callers fail closed."""


class FinalPatchStore:
    """Validated patch bytes for one run, kept in process memory (default mode)."""

    def __init__(self) -> None:
        self._files: dict[str, list[dict[str, str]]] = {}
        self._lock = threading.Lock()

    def save(self, run_id: str, files: list[dict[str, str]]) -> None:
        with self._lock:
            self._files[run_id] = [{"path": f["path"], "content": f["content"]} for f in files]

    def load(self, run_id: str) -> list[dict[str, str]] | None:
        with self._lock:
            files = self._files.get(run_id)
            return [dict(f) for f in files] if files is not None else None


def _encryption_key() -> bytes:
    raw = os.environ.get(ENCRYPTION_KEY_ENV, "").strip()
    try:
        key = base64.b64decode(raw, validate=True)
    except ValueError as exc:
        raise FinalPatchUnavailable(f"{ENCRYPTION_KEY_ENV} must be base64") from exc
    if len(key) != 32:
        raise FinalPatchUnavailable(f"{ENCRYPTION_KEY_ENV} must decode to 32 bytes")
    return key


def key_id(key: bytes) -> str:
    """Identifies which key encrypted a row without revealing it."""
    return hashlib.sha256(b"raphael-final-patch-key:" + key).hexdigest()[:16]


class SupabaseFinalPatchStore(FinalPatchStore):
    """AES-256-GCM ciphertext in ``raphael_core.final_patches``; the key never reaches the database."""

    def save(self, run_id: str, files: list[dict[str, str]]) -> None:
        key = _encryption_key()
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from raphael_agent.store.supabase_db import transaction

        nonce = os.urandom(12)
        plaintext = json.dumps([{"path": f["path"], "content": f["content"]} for f in files]).encode("utf-8")
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, run_id.encode("utf-8"))
        with transaction() as conn:
            conn.execute(
                "INSERT INTO raphael_core.final_patches (run_id, key_id, nonce, ciphertext, digest) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (run_id) DO UPDATE SET key_id = EXCLUDED.key_id, "
                "nonce = EXCLUDED.nonce, ciphertext = EXCLUDED.ciphertext, digest = EXCLUDED.digest, "
                "created_at = now()",
                (run_id, key_id(key), nonce, ciphertext, patch_digest(files)),
            )

    def load(self, run_id: str) -> list[dict[str, str]] | None:
        key = _encryption_key()
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from raphael_agent.store.supabase_db import transaction

        with transaction() as conn:
            row = conn.execute(
                "SELECT key_id, nonce, ciphertext FROM raphael_core.final_patches WHERE run_id = %s",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        if row["key_id"] != key_id(key):
            raise FinalPatchUnavailable("final patch was encrypted with a different key")
        try:
            plaintext = AESGCM(key).decrypt(bytes(row["nonce"]), bytes(row["ciphertext"]), run_id.encode("utf-8"))
        except InvalidTag as exc:
            raise FinalPatchUnavailable("final patch failed authentication") from exc
        return json.loads(plaintext.decode("utf-8"))


def open_final_patch_store() -> FinalPatchStore:
    from .shared_state import shared_state_enabled

    return SupabaseFinalPatchStore() if shared_state_enabled() else FinalPatchStore()
