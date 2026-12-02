from __future__ import annotations

import argparse
from pathlib import Path
from urllib.parse import quote

from common.quality import run_checkpoint
from common.settings import PlatformSettings

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=["critical"], default="critical")
    parser.add_argument("--connection-string", help="Override the configured Trino SQLAlchemy URL")
    parser.add_argument(
        "--report", type=Path, default=ROOT / "great_expectations/uncommitted/critical.json"
    )
    args = parser.parse_args()
    settings = PlatformSettings()
    uri = args.connection_string or (
        f"trino://{quote(settings.trino_user, safe='')}@{settings.trino_host}:"
        f"{settings.trino_port}/{settings.trino_catalog}/{settings.trino_schema}"
    )
    success = run_checkpoint(
        uri, ROOT / "great_expectations/checkpoints/commerce_critical_checkpoint.json", args.report
    )
    print(f"Critical quality checks {'passed' if success else 'FAILED'}; report: {args.report}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
