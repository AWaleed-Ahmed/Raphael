"""Guard the evidence boundary: this work must not alter connector-v1 bytes."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path


EXPECTED_SHA256 = {
    "ack.schema.json": "9dff43bdbeab67b941f6dbe77492ea02f4900863fa31bea9bc6c56dd99bd3675",
    # contracts-v1.5.0 intentionally adds propose_patch to the action and result verbs.
    # contracts-v1.6.0 intentionally adds propose_and_validate to the same two schemas.
    "action.schema.json": "0fa23502c639af26e94886d0836ba4cb73c44a635e0d9bfd55a7cdd14c20b767",
    "envelope.schema.json": "62665135852cac0ca79de4c881562cc263ced1f9da47a4d2f6cd14cc3ed55919",
    "error.schema.json": "911ac2f23905f5e402fc797992e23053b36b74153360d9e2ca506993edad6540",
    "job.schema.json": "89ec68894ba99c1bf35436ba5df4b5d4a8e4aad8fe9ecfea4ef70ae9e5f4a94c",
    "result.schema.json": "60ae211ec615223397589df80596623fb746caf93294b95eb615e7a8b049ef5f",
    "lease-claim.schema.json": "972dfb66a2146989318b6c8b0a80d71159399bf13d5bced2fe2bc78c71df755e",
    "lease-renewal-request.schema.json": "ef8716a25deb0f733f83c3e37e7c86489953dd4d9138f42dbc477ed38ad96f9b",
    "terminal.schema.json": "176a53afb358f2cd5401ba6a34b8d6cb00feb114194fb996746eeb1d7b49d9b1",
}


def test_connector_v1_public_schema_bytes_are_unchanged() -> None:
    repo = Path(__file__).resolve().parents[2]
    root = repo / "contracts" / "sandbox" / "connector" / "v1"
    actual = {}
    for path in sorted(root.glob("*.json")):
        # Hash exact committed bytes, independent of core.autocrlf checkout
        # conversion. Also reject local edits, not just committed schema drift.
        blob = subprocess.check_output(
            ["git", "show", f"HEAD:{path.relative_to(repo).as_posix()}"], cwd=repo
        )
        assert path.read_bytes() in (blob, blob.replace(b"\n", b"\r\n")), path.name
        actual[path.name] = hashlib.sha256(blob).hexdigest()
    assert actual == EXPECTED_SHA256
