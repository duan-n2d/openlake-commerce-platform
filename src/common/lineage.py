"""OpenLineage run events: durable local audit plus optional DataHub HTTP delivery."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import requests
from filelock import FileLock
from filelock import Timeout as LockTimeout
from openlineage.client.facet import DataSourceDatasetFacet
from openlineage.client.run import InputDataset, Job, OutputDataset, Run, RunEvent, RunState
from openlineage.client.serde import Serde

# Identify the SDK that serializes these events. DataHub 1.0 derives the
# orchestrator from the OpenLineage integration path in this standard field.
PRODUCER = "https://github.com/OpenLineage/OpenLineage/tree/main/client/python"
TRINO_NAMESPACE = "trino://trino:8080"
KAFKA_NAMESPACE = "kafka://kafka:9092"
Dataset = tuple[str, str]
LOGGER = logging.getLogger(__name__)


def warehouse(name: str) -> Dataset:
    return TRINO_NAMESPACE, name if name.startswith("iceberg.") else f"iceberg.{name}"


def emit(
    name: str,
    run_id: str,
    state: RunState,
    *,
    inputs: Sequence[Dataset] = (),
    outputs: Sequence[Dataset] = (),
    event_time: str | None = None,
) -> dict:
    def dataset(cls, ref):
        namespace, table = ref
        return cls(
            namespace=namespace,
            name=table,
            facets={"dataSource": DataSourceDatasetFacet(name=namespace, uri=namespace)},
        )

    event = RunEvent(
        eventType=state,
        eventTime=event_time or datetime.now(UTC).isoformat(),
        run=Run(runId=run_id),
        job=Job(namespace="openlake-commerce-local", name=name),
        producer=PRODUCER,
        inputs=[dataset(InputDataset, item) for item in inputs],
        outputs=[dataset(OutputDataset, item) for item in outputs],
    )
    payload = json.loads(Serde.to_json(event))
    strict = os.getenv("OPENLINEAGE_STRICT", "false").lower() == "true"
    try:
        path = Path(os.getenv("OPENLINEAGE_JOURNAL", "logs/openlineage/events.jsonl"))
        path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(path) + ".lock", timeout=10), path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload) + "\n")
        url = os.getenv("OPENLINEAGE_URL")
        if url:
            headers = (
                {"Authorization": f"Bearer {os.environ['DATAHUB_TOKEN']}"}
                if os.getenv("DATAHUB_TOKEN")
                else {}
            )
            response = requests.post(
                url, json=payload, headers=headers, timeout=10 if strict else 2
            )
            response.raise_for_status()
    except (OSError, requests.RequestException, TimeoutError, LockTimeout):
        LOGGER.exception("OpenLineage delivery failed for %s (%s)", name, state)
        if strict:
            raise
    return payload


@contextmanager
def traced_job(
    name: str, *, inputs: Sequence[Dataset] = (), outputs: Sequence[Dataset] = ()
) -> Iterator[str]:
    run_id = str(uuid4())
    emit(name, run_id, RunState.START, inputs=inputs, outputs=outputs)
    try:
        yield run_id
    except BaseException:
        try:
            emit(name, run_id, RunState.FAIL, inputs=inputs, outputs=outputs)
        except Exception:
            LOGGER.exception("Could not record failed run %s", run_id)
        raise
    else:
        emit(name, run_id, RunState.COMPLETE, inputs=inputs, outputs=outputs)


def manifest_ref(node: dict) -> Dataset:
    return warehouse(
        ".".join(
            (
                node["database"],
                node["schema"],
                node.get("alias") or node.get("identifier") or node["name"],
            )
        )
    )


def emit_dbt_results(manifest: dict, results: dict) -> None:
    """Only report actual executed models; never turn skipped models into successes."""
    nodes = {**manifest.get("sources", {}), **manifest["nodes"]}
    invocation = results["metadata"]["invocation_id"]
    for result in results["results"]:
        node = nodes.get(result["unique_id"], {})
        if node.get("resource_type") != "model" or result["status"] in {"skipped", "skip"}:
            continue
        if node.get("config", {}).get("materialized") == "ephemeral":
            continue
        inputs = [
            manifest_ref(nodes[parent])
            for parent in node["depends_on"]["nodes"]
            if parent in nodes and nodes[parent].get("resource_type") in {"model", "source"}
        ]
        outputs = [manifest_ref(node)]
        run_id = str(uuid5(NAMESPACE_URL, f"{invocation}/{result['unique_id']}"))
        timing = next((item for item in result["timing"] if item["name"] == "execute"), None)
        if timing is None:
            continue
        emit(
            f"dbt.{node['name']}",
            run_id,
            RunState.START,
            inputs=inputs,
            outputs=outputs,
            event_time=timing["started_at"],
        )
        state = RunState.COMPLETE if result["status"] == "success" else RunState.FAIL
        emit(
            f"dbt.{node['name']}",
            run_id,
            state,
            inputs=inputs,
            outputs=outputs,
            event_time=timing["completed_at"],
        )


def build_dbt(project: Path, profiles: Path) -> None:
    result_path = project / "target/run_results.json"
    before = result_path.stat().st_mtime_ns if result_path.exists() else None
    with traced_job("dbt.build"):
        result = subprocess.run(  # noqa: S603 - fixed executable and explicit argument list
            ["dbt", "build", "--project-dir", str(project), "--profiles-dir", str(profiles)],  # noqa: S607 - installed dbt CLI
            check=False,
        )
        if result_path.exists() and result_path.stat().st_mtime_ns != before:
            emit_dbt_results(
                json.loads((project / "target/manifest.json").read_text()),
                json.loads(result_path.read_text()),
            )
        result.check_returncode()


def flink_branches(source_tables: Sequence[str]) -> dict[str, list[str]]:
    branches = {f"silver.{table}": [table] for table in source_tables}
    branches.update(
        {
            "bronze.raw_cdc_events": list(source_tables),
            "gold.realtime_order_metrics": ["orders", "payments"],
            "gold.inventory_risk_alerts": ["inventory", "products"],
            "gold.campaign_conversion_events": ["clickstream_events"],
            "gold.customer_activity_sessions": ["clickstream_events"],
        }
    )
    return branches


def observe_flink(url: str, source_tables: Sequence[str]) -> None:
    response = requests.get(f"{url}/jobs/overview", timeout=10)
    response.raise_for_status()
    jobs = [
        job
        for job in response.json()["jobs"]
        if job["name"] == "openlake-commerce-streaming" and job["state"] == "RUNNING"
    ]
    if len(jobs) != 1:
        raise RuntimeError(f"Expected one running Flink job, found {len(jobs)}")
    job_id = UUID(jobs[0]["jid"])
    for target, sources in flink_branches(source_tables).items():
        emit(
            f"flink.{target}",
            str(uuid5(job_id, target)),
            RunState.RUNNING,
            inputs=[(KAFKA_NAMESPACE, f"openlake_pg.public.{table}") for table in sources],
            outputs=[warehouse(target)],
        )


def replay(path: Path, url: str) -> int:
    # Snapshot the journal: replay does not append duplicate local records.
    with FileLock(str(path) + ".lock", timeout=10):
        events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for index, payload in enumerate(events, start=1):
        # Older local journals identified the project rather than the SDK.
        if payload.get("producer") == "https://github.com/duan-n2d/openlake-commerce-platform":
            payload["producer"] = PRODUCER
        headers = (
            {"Authorization": f"Bearer {os.environ['DATAHUB_TOKEN']}"}
            if os.getenv("DATAHUB_TOKEN") else {}
        )
        response = requests.post(url, json=payload, headers=headers, timeout=30)
        response.raise_for_status()
        if index % 25 == 0:
            print(f"Delivered {index}/{len(events)} journal events.", flush=True)
    return len(events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["dbt", "observe-flink", "replay"])
    parser.add_argument("--project-dir", type=Path, default=Path("dbt"))
    parser.add_argument("--profiles-dir", type=Path, default=Path("dbt"))
    parser.add_argument("--flink-url", default="http://flink-jobmanager:8081")
    args = parser.parse_args()
    if args.command == "dbt":
        build_dbt(args.project_dir, args.profiles_dir)
    elif args.command == "observe-flink":
        from common.runtime_checks import TABLE_KEYS

        observe_flink(args.flink_url, list(TABLE_KEYS))
    else:
        url = os.environ["OPENLINEAGE_URL"]
        print(
            f"Replayed {replay(Path(os.getenv('OPENLINEAGE_JOURNAL', 'logs/openlineage/events.jsonl')), url)} events."
        )


if __name__ == "__main__":
    main()
