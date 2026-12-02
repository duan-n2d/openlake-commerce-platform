from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import requests

from common.lineage import emit_dbt_results, replay, traced_job, warehouse


@pytest.fixture
def journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("OPENLINEAGE_JOURNAL", str(path))
    monkeypatch.delenv("OPENLINEAGE_URL", raising=False)
    monkeypatch.delenv("OPENLINEAGE_STRICT", raising=False)
    return path


def events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_failed_execution_never_emits_complete(journal: Path) -> None:
    with pytest.raises(ValueError, match="failed query"):
        with traced_job("test.job", inputs=[warehouse("silver.orders")]):
            raise ValueError("failed query")
    rows = events(journal)
    assert [row["eventType"] for row in rows] == ["START", "FAIL"]
    assert rows[0]["run"]["runId"] == rows[1]["run"]["runId"]
    assert rows[0]["inputs"][0]["name"] == "iceberg.silver.orders"


def test_parallel_event_writers_preserve_complete_json_records(journal: Path) -> None:
    def execute(index: int) -> None:
        with traced_job(f"test.concurrent.{index}"):
            pass

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(execute, range(16)))
    rows = events(journal)
    assert len(rows) == 32
    assert len({row["run"]["runId"] for row in rows}) == 16
    assert sum(row["eventType"] == "COMPLETE" for row in rows) == 16


def test_replay_preserves_journal_and_run_identity_with_authentication(
    journal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with traced_job("test.replay"):
        pass
    original = journal.read_bytes()
    monkeypatch.setenv("DATAHUB_TOKEN", "test-token")
    delivered = []

    def receive(url, *, json, headers, timeout):
        assert headers == {"Authorization": "Bearer test-token"}
        delivered.append(json)
        response = requests.Response()
        response.status_code = 200
        return response

    monkeypatch.setattr("common.lineage.requests.post", receive)
    assert replay(journal, "http://receiver.invalid/lineage") == 2
    assert replay(journal, "http://receiver.invalid/lineage") == 2
    assert delivered[:2] == delivered[2:] == events(journal)
    assert journal.read_bytes() == original


def test_unavailable_receiver_does_not_break_default_data_execution(
    journal: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENLINEAGE_URL", "http://receiver.invalid/lineage")

    def fail(*args, **kwargs):
        raise requests.ConnectionError("receiver unavailable")

    monkeypatch.setattr("common.lineage.requests.post", fail)
    with traced_job("test.offline"):
        pass
    assert [row["eventType"] for row in events(journal)] == ["START", "COMPLETE"]


def test_dbt_actual_results_keep_aliases_failure_states_and_skip_unexecuted_nodes(
    journal: Path,
) -> None:
    source = {
        "resource_type": "source",
        "database": "iceberg",
        "schema": "silver",
        "name": "campaigns",
        "identifier": "marketing_campaigns",
    }
    model = {
        "resource_type": "model",
        "database": "iceberg",
        "schema": "gold",
        "name": "campaign",
        "alias": "dim_campaign",
        "depends_on": {"nodes": ["source.campaigns"]},
        "config": {"materialized": "table"},
    }
    manifest = {
        "sources": {"source.campaigns": source},
        "nodes": {
            "model.ok": model,
            "model.bad": {**model, "name": "bad"},
            "model.skip": {**model, "name": "skip"},
        },
    }
    timing = [
        {
            "name": "execute",
            "started_at": "2026-12-02T10:00:00Z",
            "completed_at": "2026-12-02T10:01:00Z",
        }
    ]
    results = {
        "metadata": {"invocation_id": "invocation"},
        "results": [
            {"unique_id": "model.ok", "status": "success", "timing": timing},
            {"unique_id": "model.bad", "status": "error", "timing": timing},
            {"unique_id": "model.skip", "status": "skipped", "timing": []},
        ],
    }
    emit_dbt_results(manifest, results)
    rows = events(journal)
    assert [row["eventType"] for row in rows] == ["START", "COMPLETE", "START", "FAIL"]
    assert rows[0]["inputs"][0]["name"] == "iceberg.silver.marketing_campaigns"
    assert rows[0]["outputs"][0]["name"] == "iceberg.gold.dim_campaign"
    assert all(row["job"]["name"] != "dbt.skip" for row in rows)
