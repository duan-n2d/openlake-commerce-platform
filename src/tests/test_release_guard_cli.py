from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path
from types import ModuleType

import pytest

from release_guard.fixture import load


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import release_guard_cli

    return release_guard_cli


def prepare(cli: ModuleType, monkeypatch: pytest.MonkeyPatch, action: str, bad_scope: bool) -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    if bad_scope:
        candidate["report_date"] = "2026-02-30"
    lineage = {
        "source_txid": 1,
        "postgres_snapshot": "2:2:",
        "reference_hash": "reference",
        "boundary_hash": "boundary",
        "as_of": "2026-12-11T00:00:00+00:00",
        "order_snapshot_id": 1,
        "refund_snapshot_id": 2,
    }
    monkeypatch.setattr(cli, "candidate_inputs", lambda *_: (fixture, fixture, candidate, lineage))
    extra = ["--simulate", "missing_f1"] if action == "attempt" else ["--expected-generation", "0"]
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "release_guard_cli.py",
            action,
            "--evidence",
            "unused",
            "--formula",
            "v2",
            "--request-id",
            "test",
            *extra,
        ],
    )


def test_attempt_records_early_scope_failure(cli, monkeypatch, capsys) -> None:
    prepare(cli, monkeypatch, "attempt", bad_scope=True)
    recorded: list[dict] = []

    def record(**kwargs):
        recorded.append(kwargs)
        return {"status": "REJECTED"}

    monkeypatch.setattr(cli, "record_rejection", record)
    monkeypatch.setattr(cli, "publish", lambda **_: pytest.fail("invalid input cannot publish"))
    cli.main()
    response = json.loads(capsys.readouterr().out)
    assert response == {"status": "REJECTED", "failed_checks": ["candidate_report_date"]}
    assert [check["name"] for check in recorded[0]["checks"]] == ["candidate_report_date"]


def test_publish_rejects_early_failure_without_calling_store(cli, monkeypatch) -> None:
    prepare(cli, monkeypatch, "publish", bad_scope=True)
    monkeypatch.setattr(cli, "publish", lambda **_: pytest.fail("invalid input cannot publish"))
    with pytest.raises(RuntimeError, match="candidate failed validation:.*candidate_report_date"):
        cli.main()


def test_valid_publish_keeps_golden_net_check(cli, monkeypatch, capsys) -> None:
    prepare(cli, monkeypatch, "publish", bad_scope=False)

    def publish(**kwargs):
        assert kwargs["net_revenue_minor"] == 35000
        assert kwargs["checks"][-1] == {
            "name": "golden_net",
            "passed": True,
            "expected": 35000,
            "actual": 35000,
        }
        return {"status": "PUBLISHED"}

    monkeypatch.setattr(cli, "publish", publish)
    cli.main()
    assert json.loads(capsys.readouterr().out) == {"status": "PUBLISHED"}
