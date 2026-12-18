"""The env manifests name every variable the code reads (Vercel-mode deploy, docs/deploy-vercel.md)."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY_SOURCES = ("agent/raphael_agent", "dispatch/raphael_dispatch", "run.py", "api", "interface")
CORE_VAR = re.compile(r"""["'](RAPHAEL_[A-Z0-9_]+|CRON_SECRET|SUPABASE_[A-Z_]+|DISPATCH_[A-Z]+|GITHUB_TOKEN)["']""")


def _python_files():
    for entry in PY_SOURCES:
        path = REPO / entry
        yield from ([path] if path.is_file() else path.rglob("*.py"))


def _names(text: str) -> set[str]:
    return set(re.findall(r"^#?\s?([A-Z][A-Z0-9_]+)=", text, re.M))


def test_core_env_example_names_every_variable_the_python_code_reads():
    read: dict[str, str] = {}
    for path in _python_files():
        if "tests" in path.parts:
            continue
        for name in CORE_VAR.findall(path.read_text(encoding="utf-8")):
            read.setdefault(name, str(path.relative_to(REPO)))
    documented = _names((REPO / ".env.example").read_text(encoding="utf-8"))
    missing = {name: where for name, where in sorted(read.items()) if name not in documented}
    assert not missing, f"read by the code but missing from .env.example: {missing}"


def test_frontend_env_example_names_every_variable_the_console_reads():
    read: set[str] = set()
    for root in ("frontend/src", "frontend/next.config.mjs"):
        base = REPO / root
        for path in ([base] if base.is_file() else base.rglob("*")):
            if path.suffix in {".js", ".jsx", ".mjs"}:
                text = path.read_text(encoding="utf-8")
                read |= set(re.findall(r"process\.env\.([A-Z][A-Z0-9_]+)", text))
                read |= set(re.findall(r"import\.meta\.env\.(VITE_[A-Z0-9_]+)", text))
    read -= {"NODE_ENV"}
    documented = _names((REPO / "frontend/.env.example").read_text(encoding="utf-8"))
    assert read <= documented, f"missing from frontend/.env.example: {sorted(read - documented)}"


def test_production_critical_variables_are_not_commented_out_in_the_core_manifest():
    live = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", (REPO / ".env.example").read_text(encoding="utf-8"), re.M))
    for name in ("RAPHAEL_RUNTIME", "RAPHAEL_AGENT_STORE", "RAPHAEL_IDENTITY_STORE", "RAPHAEL_DISPATCH_STATE",
                 "RAPHAEL_DISPATCH_BRIDGE_ENABLED", "RAPHAEL_AUTH_SOURCE", "RAPHAEL_DATABASE_URL", "CRON_SECRET",
                 "RAPHAEL_PATCH_ENCRYPTION_KEY", "RAPHAEL_FIX_LOOP", "RAPHAEL_GITHUB_WEBHOOK_SECRET"):
        assert name in live, name


def test_vercel_json_sets_the_console_api_base_at_build_time():
    import json

    build = json.loads((REPO / "frontend/vercel.json").read_text(encoding="utf-8"))["buildCommand"]
    assert "VITE_RAPHAEL_API_URL=/api/core" in build
