"""Static checks on supabase/migrations that `supabase db push` depends on.

Applying them to an empty Postgres is the CI job `db-migrations` (the real Supabase image)
and `python e2e/local_postgres.py --tests` locally; these checks catch what breaks before that.
"""

from __future__ import annotations

import re
from pathlib import Path

MIGRATIONS = sorted((Path(__file__).resolve().parents[2] / "supabase" / "migrations").glob("*.sql"))


def test_migrations_have_unique_timestamp_versions_in_apply_order():
    names = [path.name for path in MIGRATIONS]
    assert names, "no migrations found"
    versions = []
    for name in names:
        match = re.fullmatch(r"(\d{14})_[a-z0-9_]+\.sql", name)
        assert match, f"{name}: expected <14-digit timestamp>_<snake_case>.sql"
        versions.append(match.group(1))
    assert len(set(versions)) == len(versions), "two migrations share a version"
    assert versions == sorted(versions)


def test_no_migration_drops_a_schema_or_database():
    for path in MIGRATIONS:
        sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8")).lower()
        assert "drop schema" not in sql and "drop database" not in sql, f"{path.name} drops a schema"
