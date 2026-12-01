"""Assemble the Vercel function bundle and check it (Vercel mode, phase 5).

Mirrors what Vercel ships for api/index.py: tracked project files minus
vercel.json ``excludeFiles``, plus requirements.txt installed into the bundle.
Fails if the unpacked size reaches the Python function limit, if local-ML
packages are bundled, or if the entry point does not import from the bundle.

    python tools/vercel_bundle.py --out /tmp/vercel-bundle
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMIT_BYTES = 500 * 1024 * 1024  # Vercel's uncompressed Python function limit
ML_PACKAGES = ("numpy", "scipy", "sklearn", "joblib")


def exclude_patterns() -> list[str]:
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    raw = config["functions"]["api/index.py"]["excludeFiles"]
    return raw.strip("{}").split(",")


def excluded(path: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if pattern.endswith("/**") and (path + "/").startswith(pattern[:-2]):
            return True
        if pattern.startswith("**/") and pattern.endswith("/**") and f"/{pattern[3:-3]}/" in f"/{path}":
            return True
        if fnmatch.fnmatch(path, pattern) and "/" not in pattern:
            if "/" not in path:
                return True
    return False


def size_of(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file() and not path.is_symlink())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out: Path = args.out
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    patterns = exclude_patterns()
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT).decode().split("\0")
    kept = [path for path in tracked if path and not excluded(path, patterns)]
    for path in kept:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / path, target)
    project_bytes = size_of(out)

    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--target", str(out / "_deps"),
                    "-r", str(ROOT / "requirements.txt")], check=True)
    total = size_of(out)
    bundled_ml = [name for name in ML_PACKAGES if (out / "_deps" / name).exists()]
    print(f"project files: {len(kept)} ({project_bytes / 1e6:.1f} MB); total with dependencies: {total / 1e6:.1f} MB; "
          f"limit {LIMIT_BYTES / 1e6:.0f} MB")

    failures = []
    if total >= LIMIT_BYTES:
        failures.append("bundle exceeds the Vercel Python function limit")
    if bundled_ml:
        failures.append(f"local-ML packages bundled: {bundled_ml}")
    for required in ("api/index.py", "run.py", "agent/raphael_agent/__init__.py", "dispatch/raphael_dispatch/__init__.py",
                     "contracts/sandbox/connector/v1/action.schema.json"):
        if not (out / required).is_file():
            failures.append(f"missing from bundle: {required}")
    if any(path.startswith(("frontend/", "agent/tests/", "dispatch/tests/")) for path in kept):
        failures.append("excluded paths leaked into the bundle")

    # Import the entry point using only the bundle (isolated interpreter, bundle on the path).
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": f"{out / '_deps'}{os.pathsep}{out}",
           "RAPHAEL_RUNTIME": "vercel", "HOME": str(out)}
    smoke = subprocess.run([sys.executable, "-I", "-c",
                            "import sys; sys.path[:0] = __import__('os').environ['PYTHONPATH'].split(__import__('os').pathsep); "
                            "import importlib.util as u; s = u.spec_from_file_location('index', 'api/index.py'); "
                            "m = u.module_from_spec(s); s.loader.exec_module(m); "
                            "from starlette.testclient import TestClient; "
                            "assert TestClient(m.app).get('/health').status_code == 200; print('entry ok')"],
                           cwd=out, env=env, capture_output=True, text=True)
    print(smoke.stdout.strip() or smoke.stderr.strip()[-2000:])
    if smoke.returncode != 0:
        failures.append("api/index.py does not import from the bundle")
    for failure in failures:
        print(f"FAIL: {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
