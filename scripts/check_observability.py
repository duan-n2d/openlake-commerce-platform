"""Check persisted/searchable metadata and real OpenLineage jobs in DataHub."""

from __future__ import annotations

import json
import os
from pathlib import Path

from filelock import FileLock

from common.bi import SupersetClient, asset_uuid
from common.metadata import DataHubClient, dataset_urn
from common.runtime_checks import wait_for


def main() -> None:
    client = DataHubClient()

    def catalog() -> None:
        urn = dataset_urn("trino", "iceberg.gold.mart_daily_revenue")
        schema = json.dumps(client.aspect(urn, "schemaMetadata"))
        assert "gross_revenue" in schema and "captured_revenue" in schema
        lineage = json.dumps(client.aspect(urn, "upstreamLineage"))
        assert dataset_urn("trino", "iceberg.gold.fact_order") in lineage
        silver = json.dumps(
            client.aspect(dataset_urn("trino", "iceberg.silver.orders"), "upstreamLineage")
        )
        assert dataset_urn("kafka", "openlake_pg.public.orders") in silver
        kafka = json.dumps(
            client.aspect(dataset_urn("kafka", "openlake_pg.public.orders"), "upstreamLineage")
        )
        assert dataset_urn("postgres", "commerce.commerce.orders") in kafka
        chart = f"urn:li:chart:(superset,{asset_uuid('chart', 'daily-revenue')})"
        assert urn in json.dumps(client.aspect(chart, "chartInfo"))
        board = f"urn:li:dashboard:(superset,{asset_uuid('dashboard', 'executive-revenue')})"
        assert chart in json.dumps(client.aspect(board, "dashboardInfo"))

    wait_for(catalog, "DataHub stores schemas and source-to-dashboard relationships", 180)

    def search(kind: str, query: str) -> dict:
        response = client.session.post(
            f"{client.url}/api/graphql",
            json={
                "query": f"query($q: String!) {{ search(input: {{type: {kind}, query: $q, start: 0, count: 100}}) {{ total searchResults {{ entity {{ urn }} }} }} }}",
                "variables": {"q": query},
            },
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        assert not payload.get("errors"), payload
        return payload["data"]["search"]

    def searchable() -> None:
        results = search("DATASET", "iceberg.gold.mart_daily_revenue")
        assert any(
            item["entity"]["urn"] == dataset_urn("trino", "iceberg.gold.mart_daily_revenue")
            for item in results["searchResults"]
        ), results
        jobs = search("DATA_JOB", "dbt.mart_daily_revenue")
        assert jobs["total"] > 0, "OpenLineage run did not materialize a DataHub job"
        dashboards = search("DASHBOARD", "OpenLake")
        assert dashboards["total"] >= 7, dashboards

    wait_for(
        searchable, "DataHub search indexes real datasets, dashboards, and OpenLineage jobs", 180
    )
    assets = SupersetClient().assets()
    assert len(assets) == 7 and sum(len(board["charts"]) for board in assets) == 15
    response = client.session.get(
        os.getenv("DATAHUB_FRONTEND_URL", "http://datahub-frontend:9002"), timeout=15
    )
    response.raise_for_status()
    path = Path(os.getenv("OPENLINEAGE_JOURNAL", "logs/openlineage/events.jsonl"))
    with FileLock(str(path) + ".lock", timeout=10):
        events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for job in ("dbt.mart_daily_revenue", "quality.critical", "superset.verify_publish"):
        runs: dict[str, set[str]] = {}
        for event in events:
            if event["job"]["name"] == job:
                runs.setdefault(event["run"]["runId"], set()).add(event["eventType"])
        assert any({"START", "COMPLETE"}.issubset(states) for states in runs.values()), job
    assert any(
        event["job"]["name"] == "flink.silver.orders" and event["eventType"] == "RUNNING"
        for event in events
    )
    print(
        "PASS: Superset, DataHub UI/search/schema/lineage, and durable OpenLineage run lifecycle."
    )


if __name__ == "__main__":
    main()
