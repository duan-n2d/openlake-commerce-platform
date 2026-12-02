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
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(result.describe(), encoding="utf-8")
    return bool(result.success)
