"""Publish live schemas, dbt relationships, and managed BI assets to DataHub REST."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

import psycopg
import requests

from api.repository import AnalyticsRepository
from common.bi import ROOT, SPEC_PATH, SupersetClient
from common.lineage import flink_branches
from common.settings import PlatformSettings

# Match the pinned DataHub OpenLineage receiver's default fabric type.
ENV = "PROD"


def dataset_urn(platform: str, name: str) -> str:
    return f"urn:li:dataset:(urn:li:dataPlatform:{platform},{name},{ENV})"


def schema_aspect(platform: str, name: str, columns: list[dict]) -> dict:
    fields = []
    for column in columns:
        native = column["data_type"].lower()
        kind = "StringType"
        if any(word in native for word in ("int", "decimal", "double", "real", "numeric")):
            kind = "NumberType"
        elif native == "boolean":
            kind = "BooleanType"
        elif "timestamp" in native or native == "time":
            kind = "TimeType"
        elif native == "date":
            kind = "DateType"
        fields.append(
            {
                "fieldPath": column["column_name"],
                "nativeDataType": column["data_type"],
                "type": {"type": {f"com.linkedin.schema.{kind}": {}}},
                "nullable": column.get("is_nullable", "YES") == "YES",
                "description": "",
            }
        )
    raw = json.dumps(fields, sort_keys=True)
    return {
        "schemaName": name,
        "platform": f"urn:li:dataPlatform:{platform}",
        "version": 0,
        "hash": hashlib.sha256(raw.encode()).hexdigest(),
        "fields": fields,
        "platformSchema": {"com.linkedin.schema.OtherSchema": {"rawSchema": raw}},
    }


class DataHubClient:
    def __init__(self, url: str | None = None):
        self.url = (url or os.getenv("DATAHUB_GMS_URL", "http://datahub-gms:8080")).rstrip("/")
        self.session = requests.Session()
        if os.getenv("DATAHUB_TOKEN"):
            self.session.headers["Authorization"] = f"Bearer {os.environ['DATAHUB_TOKEN']}"
        self.session.headers["X-RestLi-Protocol-Version"] = "2.0.0"
        self.count = 0

    def emit(self, urn: str, aspect: str, value: dict) -> None:
        entity = urn.split(":", 3)[2]
        response = self.session.post(
            f"{self.url}/aspects?action=ingestProposal",
            json={
                "proposal": {
                    "entityType": entity,
                    "entityUrn": urn,
                    "changeType": "UPSERT",
                    "aspectName": aspect,
                    "aspect": {"value": json.dumps(value), "contentType": "application/json"},
                },
                "async": "false",
            },
            timeout=30,
        )
        if not response.ok:
            raise RuntimeError(
                f"DataHub {aspect} for {urn}: {response.status_code} {response.text[:1000]}"
            )
        self.count += 1

    def aspect(self, urn: str, name: str) -> dict:
        response = self.session.get(
            f"{self.url}/aspects/{quote(urn, safe='')}",
            params={"aspect": name, "version": 0},
            timeout=30,
        )
        response.raise_for_status()
        return response.json()

    def lineage(self, target: str, parents: list[str]) -> None:
        self.emit(
            target,
            "upstreamLineage",
            {
                "upstreams": [
                    {"dataset": parent, "type": "TRANSFORMED"} for parent in sorted(set(parents))
                ]
            },
        )

    def dataset(self, platform: str, name: str, columns: list[dict], description: str) -> str:
        urn = dataset_urn(platform, name)
        self.emit(
            urn,
            "datasetProperties",
            {
                "name": name,
                "description": description,
                "customProperties": {
                    "project": "openlake-commerce-platform",
                    "managedBy": "scripts/publish_metadata.py",
                },
            },
        )
        self.emit(urn, "schemaMetadata", schema_aspect(platform, name, columns))
        self.emit(urn, "status", {"removed": False})
        return urn


def publish_metadata(manifest_path: Path, *, client: DataHubClient | None = None) -> dict:
    client = client or DataHubClient()
    repo = AnalyticsRepository()
    rows = repo.query("""SELECT table_schema, table_name, column_name, data_type, is_nullable
        FROM iceberg.information_schema.columns
        WHERE table_schema IN ('bronze', 'silver', 'gold') ORDER BY table_schema, table_name, ordinal_position""")
    tables: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if "__dbt_" not in row["table_name"]:
            tables[f"iceberg.{row['table_schema']}.{row['table_name']}"].append(row)
    for name, columns in tables.items():
        client.dataset(
            "trino", name, columns, "Live OpenLake Iceberg table or dbt view queried through Trino."
        )
    with psycopg.connect(PlatformSettings().postgres_dsn) as conn:
        rows = conn.execute("""SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns
            WHERE table_schema = 'commerce' ORDER BY table_name, ordinal_position""").fetchall()
    sources: dict[str, list[dict]] = defaultdict(list)
    for table, column, native, nullable in rows:
        sources[table].append({"column_name": column, "data_type": native, "is_nullable": nullable})
    for table, columns in sources.items():
        postgres = client.dataset(
            "postgres",
            f"commerce.commerce.{table}",
            columns,
            "Operational commerce source captured by Debezium.",
        )
        kafka = client.dataset(
            "kafka",
            f"openlake_pg.public.{table}",
            [
                {**column, "column_name": f"{image}.{column['column_name']}", "is_nullable": "YES"}
                for image in ("before", "after") for column in columns
            ]
            + [{"column_name": "op", "data_type": "string"}],
            "Debezium change envelope; deletes use before and op=d.",
        )
        client.lineage(kafka, [postgres])
        client.lineage(dataset_urn("trino", f"iceberg.silver.{table}"), [kafka])
    client.lineage(
        dataset_urn("trino", "iceberg.bronze.raw_cdc_events"),
        [dataset_urn("kafka", f"openlake_pg.public.{table}") for table in sources],
    )
    for target, parents in flink_branches(list(sources)).items():
        client.lineage(
            dataset_urn("trino", f"iceberg.{target}"),
            [dataset_urn("kafka", f"openlake_pg.public.{parent}") for parent in parents],
        )
    manifest = json.loads(manifest_path.read_text())
    nodes = {**manifest["sources"], **manifest["nodes"]}

    def ref(node: dict) -> str:
        return dataset_urn(
            "trino",
            ".".join(
                (
                    node["database"],
                    node["schema"],
                    node.get("alias") or node.get("identifier") or node["name"],
                )
            ),
        )

    for node in manifest["nodes"].values():
        if node["resource_type"] == "model":
            client.lineage(
                ref(node),
                [
                    ref(nodes[parent])
                    for parent in node["depends_on"]["nodes"]
                    if parent in nodes and nodes[parent]["resource_type"] in {"model", "source"}
                ],
            )
    client.lineage(
        dataset_urn("trino", "iceberg.gold.mart_data_quality"),
        [
            dataset_urn("trino", f"iceberg.{name}")
            for name in ("silver.orders", "silver.payments", "bronze.raw_cdc_events")
        ],
    )
    spec = json.loads(SPEC_PATH.read_text())
    assets = SupersetClient().assets()
    modified = {"time": int(time.time() * 1000), "actor": "urn:li:corpuser:datahub"}
    for board in assets:
        chart_urns = []
        for chart in board["charts"]:
            urn = f"urn:li:chart:(superset,{chart['uuid']})"
            source = spec["datasets"][chart["spec"]["dataset"]]
            client.emit(
                urn,
                "chartInfo",
                {
                    "title": chart["spec"]["title"],
                    "description": board["spec"]["description"],
                    "lastModified": modified,
                    "inputs": [
                        {"string": dataset_urn(
                            "trino", f"iceberg.gold.{source.get('upstream', source['table'])}"
                        )}
                    ],
                    "chartUrl": f"http://localhost:8088/explore/?slice_id={chart['id']}",
                    "type": {"table": "TABLE", "line": "LINE", "number": "TEXT"}[
                        chart["spec"]["type"]
                    ],
                },
            )
            chart_urns.append(urn)
        client.emit(
            f"urn:li:dashboard:(superset,{board['uuid']})",
            "dashboardInfo",
            {
                "title": board["spec"]["title"],
                "description": board["spec"]["description"],
                "lastModified": modified,
                "charts": chart_urns,
                "dashboardUrl": f"http://localhost:8088/superset/dashboard/{board['slug']}/",
            },
        )
    result = {
        "warehouse_datasets": len(tables),
        "source_datasets": len(sources),
        "kafka_datasets": len(sources),
        "dashboards": len(assets),
        "charts": sum(len(board["charts"]) for board in assets),
        "aspects": client.count,
    }
    output = ROOT / "logs/metadata/publish.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2))
    return result
