from __future__ import annotations

import argparse
import json
from pathlib import Path

REQUIRED_PATHS = [
    "README.md",
    "docker-compose.yml",
    ".env.example",
    "Makefile",
    "infra/postgres/init.sql",
    "infra/debezium/postgres-connector.json",
    "infra/kafka/topics.txt",
    "scripts/create_iceberg_tables.sql",
    "dbt/dbt_project.yml",
    "dagster_project/definitions.py",
    "great_expectations/checkpoints/commerce_critical_checkpoint.json",
    "superset/dashboards/commerce.json",
    "superset/dashboards/openlake_commerce_dashboard.zip",
    "superset/bootstrap.py",
    "src/common/metadata.py",
    "src/common/lineage.py",
]


def static_check(root: Path) -> None:
    missing = [path for path in REQUIRED_PATHS if not (root / path).exists()]
    if missing:
        raise AssertionError(f"Missing required files: {', '.join(missing)}")

    connector = json.loads((root / "infra/debezium/postgres-connector.json").read_text())
    assert connector["config"]["topic.prefix"] == "openlake_pg"
    topics = (root / "infra/kafka/topics.txt").read_text().splitlines()
    assert "openlake_pg.public.orders" in topics
    assert "openlake.metrics.revenue_per_minute" in topics
    print("Static smoke checks passed.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--static", action="store_true")
    parser.add_argument("--runtime", action="store_true")
    parser.add_argument("--phase", choices=["ingestion", "all"], default="all")
    parser.add_argument(
        "--cdc",
        action="store_true",
        help="Probe customer/order/payment CDC and clean up the fixtures",
    )
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--api-url", default="http://api:8000")
    parser.add_argument("--flink-url", default="http://flink-jobmanager:8081")
    args = parser.parse_args()
    if args.static == args.runtime:
        parser.error("Choose exactly one of --static or --runtime")
    if args.static:
        static_check(Path(__file__).resolve().parents[1])
    else:
        from common.runtime_checks import runtime_check

        runtime_check(
            phase=args.phase,
            cdc=args.cdc,
            timeout=args.timeout,
            api_url=args.api_url,
            flink_url=args.flink_url,
        )


if __name__ == "__main__":
    main()
