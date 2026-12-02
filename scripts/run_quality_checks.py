from __future__ import annotations

import argparse
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from openlineage.client.run import RunState

from common.lineage import emit, warehouse
from common.quality import publish_summary, run_checkpoint
from common.settings import PlatformSettings

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=["critical"], default="critical")
    parser.add_argument(
        "--publish-summary",
        action="store_true",
        help="Store checkpoint outcomes in the Trino BI mart",
    )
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
    run_id = str(uuid4())
    inputs = [
        warehouse(table) for table in ("silver.orders", "silver.payments", "bronze.raw_cdc_events")
    ]
    outputs = [warehouse("gold.mart_data_quality")] if args.publish_summary else []
    emit("quality.critical", run_id, RunState.START, inputs=inputs, outputs=outputs)
    try:
        success = run_checkpoint(
            uri,
            ROOT / "great_expectations/checkpoints/commerce_critical_checkpoint.json",
            args.report,
        )
        if args.publish_summary:
            publish_summary(args.report)
    except Exception:
        emit("quality.critical", run_id, RunState.FAIL, inputs=inputs, outputs=outputs)
        raise
    emit(
        "quality.critical",
        run_id,
        RunState.COMPLETE if success else RunState.FAIL,
        inputs=inputs,
        outputs=outputs,
    )
    print(f"Critical quality checks {'passed' if success else 'FAILED'}; report: {args.report}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
