"""Refresh verified ingestion, dbt marts, and quality after pipeline bootstrap."""

import os
import subprocess
import sys
from pathlib import Path

from dagster import AssetExecutionContext, Definitions, ScheduleDefinition, asset, define_asset_job

from common.lineage import traced_job

ROOT = Path(__file__).resolve().parents[1]


def _run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


@asset(group_name="source")
def postgres_seed(context: AssetExecutionContext) -> None:
    with traced_job("dagster.verify_source"):
        _run([sys.executable, "scripts/init_postgres.py"])
    context.log.info("PostgreSQL source seed verified.")


@asset(group_name="lakehouse", deps=[postgres_seed])
def silver_snapshot(context: AssetExecutionContext) -> None:
    _run([sys.executable, "scripts/smoke_test.py", "--runtime", "--phase", "ingestion"])
    context.log.info("Debezium tasks, Flink checkpoints, and ten silver tables verified.")


@asset(group_name="transform", deps=[silver_snapshot])
def dbt_gold_marts(context: AssetExecutionContext) -> None:
    _run(["dbt", "deps", "--project-dir", "dbt", "--profiles-dir", "dbt"])
    _run([sys.executable, "-m", "common.lineage", "dbt"])
    _run(["dbt", "source", "freshness", "--project-dir", "dbt", "--profiles-dir", "dbt"])
    context.log.info("dbt gold marts built and tested.")


@asset(group_name="quality", deps=[dbt_gold_marts])
def great_expectations_checkpoint(context: AssetExecutionContext) -> None:
    _run([sys.executable, "scripts/run_quality_checks.py", "--publish-summary"])
    context.log.info("Great Expectations 1.x critical checkpoint passed.")


@asset(group_name="bi", deps=[great_expectations_checkpoint])
def superset_dashboards(context: AssetExecutionContext) -> None:
    _run([sys.executable, "scripts/check_bi.py"])
    context.log.info("Superset chart queries verified and native export refreshed.")


@asset(group_name="metadata", deps=[superset_dashboards])
def datahub_metadata(context: AssetExecutionContext) -> None:
    _run([sys.executable, "-m", "common.lineage", "observe-flink"])
    _run([sys.executable, "scripts/publish_metadata.py"])
    context.log.info("Live schemas, dbt relationships, BI assets, and streaming lineage published.")


assets = [postgres_seed, silver_snapshot, dbt_gold_marts, great_expectations_checkpoint]
if os.getenv("OPENLAKE_OBSERVABILITY_ENABLED", "false").lower() == "true":
    assets += [superset_dashboards, datahub_metadata]

openlake_asset_job = define_asset_job("openlake_commerce_full_refresh")
hourly_realtime_schedule = ScheduleDefinition(
    job=openlake_asset_job,
    cron_schedule="0 * * * *",
    name="hourly_openlake_asset_refresh",
    execution_timezone="Asia/Bangkok",
)

defs = Definitions(
    assets=assets,
    jobs=[openlake_asset_job],
    schedules=[hourly_realtime_schedule],
)
