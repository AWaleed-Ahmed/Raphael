"""Vercel mode, phase 1: core runs without the local-ML packages."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ML_PACKAGES = {"numpy", "scipy", "scikit-learn", "joblib"}
# Vercel-mode-only runtime additions.
VERCEL_ONLY: set[str] = {"psycopg", "cryptography"}

BLOCKER = """
import sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in {"numpy", "scipy", "sklearn", "joblib"}:
            raise ImportError("blocked for test: " + name)
sys.meta_path.insert(0, Block())
sys.path[:0] = [%(dispatch)r, %(agent)r, %(repo)r]
"""


def _run(body: str, **env: str) -> subprocess.CompletedProcess[str]:
    script = BLOCKER % {"dispatch": str(REPO / "dispatch"), "agent": str(REPO / "agent"), "repo": str(REPO)} + body
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
        env={**__import__("os").environ, **env},
    )


def test_core_boots_and_serves_health_without_ml_packages(tmp_path):
    result = _run(
        """
import run
from starlette.testclient import TestClient
assert TestClient(run.create_app()).get("/health").status_code == 200
loaded = sorted(m for m in sys.modules if m.split(".")[0] in {"numpy", "scipy", "sklearn", "joblib"})
assert not loaded, loaded
print("ok")
""",
        RAPHAEL_MODEL_ENABLED="0",
        RAPHAEL_AGENT_DATA_DIR=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("ok")


def test_enabling_ml_without_the_packages_degrades_instead_of_crashing(tmp_path):
    result = _run(
        """
from raphael_agent.model_gateway import ModelGateway, model_error
gateway = ModelGateway()
assert gateway.classify_failure({"failure_signature": {"normalized": {"reason": "OOMKilled"}}}) is None
assert model_error(gateway) == "ImportError", model_error(gateway)
print("ok")
""",
        RAPHAEL_MODEL_ENABLED="1",
        RAPHAEL_AGENT_DATA_DIR=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr


def _names(specs: list[str]) -> set[str]:
    import re

    return {re.split(r"[<>=!~\[ ;]", spec.strip(), maxsplit=1)[0].lower() for spec in specs if spec.strip()}


def test_vercel_requirements_match_pyproject_minus_ml():
    declared = set()
    for package in ("agent", "dispatch"):
        data = tomllib.loads((REPO / package / "pyproject.toml").read_text())
        declared |= _names(data["project"]["dependencies"])
    lines = [line for line in (REPO / "requirements-vercel.txt").read_text().splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    vercel = _names(lines)
    assert not (vercel & ML_PACKAGES), "Vercel requirements must not install local-ML packages"
    assert vercel - VERCEL_ONLY == declared - ML_PACKAGES


def test_root_requirements_is_what_vercel_installs():
    """Phase 5: Vercel installs the root requirements.txt; it must equal requirements-vercel.txt."""
    def specs(name: str) -> list[str]:
        return [line.strip() for line in (REPO / name).read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#")]

    assert specs("requirements.txt") == specs("requirements-vercel.txt")
