"""Great Expectations 1.x validation using table assets and a real Checkpoint."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def run_checkpoint(connection_string: str, manifest: Path, report: Path) -> bool:
    import great_expectations as gx

    config = json.loads(manifest.read_text(encoding="utf-8"))
    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_sql(name="commerce", connection_string=connection_string)
    validations: list[Any] = []
    for table in config["tables"]:
        name = f"{table['schema']}_{table['name']}"
        asset = source.add_table_asset(
            name=name, table_name=table["name"], schema_name=table["schema"]
        )
        batch = asset.add_batch_definition_whole_table(name="all_rows")
        suite = context.suites.add(gx.ExpectationSuite(name=name))
        for rule in table["expectations"]:
            expectation = getattr(gx.expectations, rule["type"])(**rule.get("kwargs", {}))
            suite.add_expectation(expectation)
        validations.append(
            context.validation_definitions.add(
                gx.ValidationDefinition(name=name, data=batch, suite=suite)
            )
        )
    checkpoint = context.checkpoints.add(
        gx.Checkpoint(
            name=config["name"],
            validation_definitions=validations,
            result_format={"result_format": "SUMMARY"},
        )
    )
    result = checkpoint.run()
    payload = json.loads(result.describe())
    for table, validation in zip(config["tables"], payload["validation_results"], strict=True):
        validation["dataset"] = f"{table['schema']}.{table['name']}"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return bool(result.success)


def publish_summary(report: Path) -> None:
    """Persist the real checkpoint outcome for BI, including failed expectations."""
    from contextlib import closing
    from datetime import UTC, datetime
    from uuid import uuid4

    from api.repository import AnalyticsRepository

    payload = json.loads(report.read_text(encoding="utf-8"))
    run_id, observed = str(uuid4()), datetime.now(UTC).isoformat()
    with closing(AnalyticsRepository()._connection()) as conn, closing(conn.cursor()) as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS iceberg.gold.mart_data_quality (
            run_id varchar, validated_at timestamp(3) with time zone,
            dataset varchar, success boolean, evaluated_checks bigint, failed_checks bigint
        ) WITH (format = 'PARQUET')""")
        placeholders, parameters = [], []
        for validation in payload["validation_results"]:
            stats = validation["statistics"]
            placeholders.append("(?, from_iso8601_timestamp(?), ?, ?, ?, ?)")
            parameters.extend(
                [
                    run_id,
                    observed,
                    validation["dataset"],
                    validation["success"],
                    stats["evaluated_expectations"],
                    stats["unsuccessful_expectations"],
                ],
            )
        if placeholders:
            cur.execute(
                "INSERT INTO iceberg.gold.mart_data_quality VALUES " + ", ".join(placeholders),  # noqa: S608 - fixed placeholders only; all values bound separately
                parameters,
            )
