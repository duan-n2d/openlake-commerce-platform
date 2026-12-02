from __future__ import annotations

import argparse
from pathlib import Path

from common.bi import ROOT, SPEC_PATH, SupersetClient
from common.lineage import traced_job, warehouse


def main() -> None:
    import json

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--roundtrip", action="store_true", help="Export and reimport the native dashboard bundle"
    )
    parser.add_argument(
        "--export", type=Path, default=ROOT / "superset/dashboards/openlake_commerce_dashboard.zip"
    )
    args = parser.parse_args()
    spec = json.loads(SPEC_PATH.read_text())
    inputs = [
        warehouse(f"gold.{item.get('upstream', item['table'])}")
        for item in spec["datasets"].values()
    ]
    with traced_job("superset.verify_publish", inputs=inputs):
        client = SupersetClient()
        assets = client.assets()
        count = client.verify_queries(assets)
        client.export(assets, args.export)
        if args.roundtrip:
            client.import_bundle(args.export)
            imported = client.assets()
            assert [board["id"] for board in imported] == [board["id"] for board in assets]
            assert [[chart["id"] for chart in board["charts"]] for board in imported] == [
                [chart["id"] for chart in board["charts"]] for board in assets
            ]
            client.verify_queries(imported)
        print(
            f"PASS: {len(assets)} dashboards, {count} real chart queries, native ZIP export"
            + (" and idempotent reimport" if args.roundtrip else "")
        )


if __name__ == "__main__":
    main()
