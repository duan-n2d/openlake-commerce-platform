"""Apply the versioned local release-guard schema migration."""

from __future__ import annotations

from pathlib import Path

import psycopg

from common.settings import PlatformSettings


def main() -> None:
    migration_dir = Path(__file__).resolve().parents[1] / "infra/postgres/migrations"
    settings = PlatformSettings()
    with psycopg.connect(settings.postgres_dsn) as conn:
        with conn.cursor() as cur:
            for sql_path in sorted(migration_dir.glob("[0-9][0-9][0-9]_*.sql")):
                version = int(sql_path.name[:3])
                if version > 1:
                    cur.execute(
                        "SELECT 1 FROM release_guard.schema_migrations WHERE version = %s",
                        (version,),
                    )
                    if cur.fetchone():
                        continue
                cur.execute(sql_path.read_text(encoding="utf-8"))
                print(f"Release Guard migration {version:03d} applied")


if __name__ == "__main__":
    main()
