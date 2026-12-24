from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date
from pathlib import Path
from types import ModuleType

import psycopg
import pytest

from common.settings import PlatformSettings
from release_guard.fixture import load
from release_guard.read import read_net_revenue
from release_guard.store import record_rejection, rollback


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import release_guard_cli

    return release_guard_cli


def prepare(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    bad_scope: bool,
    *,
    request_id: str = "test",
    generation: int = 0,
) -> None:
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
    extra = (
        ["--simulate", "missing_f1"]
        if action == "attempt"
        else ["--expected-generation", str(generation)]
    )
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
            request_id,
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


def test_publish_records_early_failure_and_exits_nonzero(cli, monkeypatch, capsys) -> None:
    prepare(cli, monkeypatch, "publish", bad_scope=True)
    recorded: list[dict] = []

    def record(**kwargs):
        recorded.append(kwargs)
        return {"status": "REJECTED"}

    monkeypatch.setattr(cli, "record_rejection", record)
    monkeypatch.setattr(cli, "publish", lambda **_: pytest.fail("invalid input cannot publish"))
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert len(recorded) == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "REJECTED",
        "failed_checks": ["candidate_report_date"],
    }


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


@pytest.mark.skipif(
    os.environ.get("OPENLAKE_TEST_POSTGRES") != "1", reason="requires disposable CI Postgres"
)
def test_postgres_audits_rejected_publish_without_moving_pointer(cli, monkeypatch, capsys) -> None:
    cfg = PlatformSettings()
    assert (cfg.postgres_host, cfg.postgres_db) == ("127.0.0.1", "openlake_rg_test")
    root = Path(__file__).resolve().parents[2]
    with psycopg.connect(cfg.postgres_dsn) as conn:
        assert conn.execute("SELECT to_regnamespace('release_guard')").fetchone() == (None,)
        conn.execute(
            (root / "infra/postgres/migrations/001_release_guard.sql").read_text(encoding="utf-8")
        )

    def request(request_id: str, *, bad_scope: bool, generation: int) -> None:
        prepare(
            cli, monkeypatch, "publish", bad_scope, request_id=request_id, generation=generation
        )

    request("valid", bad_scope=False, generation=0)
    cli.main()
    active = json.loads(capsys.readouterr().out)
    assert active["status"] == "PUBLISHED"
    request("rejected", bad_scope=True, generation=1)
    attempts = []
    for _ in range(2):
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1
        attempts.append(json.loads(capsys.readouterr().out))
    first, retry = attempts
    assert first["status"] == "REJECTED" and first["failed_checks"] == ["candidate_report_date"]
    assert not first["retry"] and retry["retry"] and retry["report_id"] == first["report_id"]

    def reject_concurrently(_: int) -> dict:
        return record_rejection(
            request_id="concurrent",
            candidate_id=first["candidate_id"],
            report_date=date(2026, 12, 11),
            currency="USD",
            checks=[{"name": "parallel_rejection_probe", "passed": False}],
        )

    with ThreadPoolExecutor(max_workers=6) as executor:
        outcomes = list(executor.map(reject_concurrently, range(6)))
    assert sum(not result["retry"] for result in outcomes) == 1
    assert len({result["report_id"] for result in outcomes}) == 1

    request("rejected", bad_scope=False, generation=1)
    with pytest.raises(ValueError, match="request ID already used for rejected attempt"):
        cli.main()

    with psycopg.connect(cfg.postgres_dsn) as conn:
        assert conn.execute(
            "SELECT release_id, generation FROM release_guard.current_pointer"
        ).fetchone() == (
            active["release_id"],
            1,
        )
        assert conn.execute("SELECT count(*) FROM release_guard.manifests").fetchone() == (1,)
        assert conn.execute(
            "SELECT attempt_id, count(*) FROM release_guard.attempt_events WHERE status='REJECTED' GROUP BY 1 ORDER BY 1"
        ).fetchall() == [("concurrent", 1), ("rejected", 1)]
        assert conn.execute(
            "SELECT passed FROM release_guard.validation_reports WHERE report_id=%s",
            (first["report_id"],),
        ).fetchone() == (False,)
    served = read_net_revenue(date(2026, 12, 11), "USD")
    assert (served["state"], served["net_revenue_minor"], served["release_id"]) == (
        "fallback",
        35000,
        active["release_id"],
    )


    # Cross-action identity and concurrent rollback on disposable CI Postgres only.

    with pytest.raises(ValueError, match="request ID already used"):
        rollback(request_id="valid", target_release_id=active["release_id"], expected_generation=1)
    with pytest.raises(ValueError, match="request ID already used"):
        rollback(request_id="rejected", target_release_id=active["release_id"], expected_generation=1)

    request("next", bad_scope=False, generation=1)
    inputs = cli.candidate_inputs(None, "v2")
    next_lineage = {**inputs[3], "source_txid": 2}
    monkeypatch.setattr(cli, "candidate_inputs", lambda *_: (*inputs[:3], next_lineage))
    cli.main()
    next_release = json.loads(capsys.readouterr().out)
    assert next_release["generation"] == 2 and next_release["release_id"] != active["release_id"]

    def rollback_concurrently(_: int) -> dict:
        return rollback(request_id="rollback", target_release_id=active["release_id"], expected_generation=2)

    with ThreadPoolExecutor(max_workers=6) as executor:
        outcomes = list(executor.map(rollback_concurrently, range(6)))
    assert sum(not result["retry"] for result in outcomes) == 1
    assert {result["generation"] for result in outcomes} == {3}
    with pytest.raises(ValueError, match="request ID already used"):
        record_rejection(
            request_id="rollback", candidate_id=first["candidate_id"], report_date=date(2026, 12, 11),
            currency="USD", checks=[{"name": "invalid", "passed": False}],
        )
    request("rollback", bad_scope=False, generation=3)
    with pytest.raises(ValueError, match="request ID already used"):
        cli.main()
    with psycopg.connect(cfg.postgres_dsn) as conn:
        assert conn.execute("SELECT release_id, generation FROM release_guard.current_pointer").fetchone() == (active["release_id"], 3)
        assert conn.execute("SELECT action, count(*) FROM release_guard.pointer_audit WHERE request_id='rollback' GROUP BY action").fetchall() == [("ROLLBACK", 1)]
        assert conn.execute("SELECT count(*) FROM release_guard.attempt_events WHERE attempt_id='rollback'").fetchone() == (0,)

@pytest.mark.parametrize("action", ["publish", "attempt"])
@pytest.mark.parametrize("field,value", [("currency", "usd"), ("report_date", "2026-02-30")])
def test_cli_refuses_malformed_fixture_scope(cli, monkeypatch, action, field, value) -> None:
    prepare(cli, monkeypatch, action, bad_scope=False)
    fixture, reference, candidate, lineage = cli.candidate_inputs(None, "v2")
    fixture[field] = value
    candidate[field] = value
    monkeypatch.setattr(cli, "candidate_inputs", lambda *_: (fixture, reference, candidate, lineage))
    monkeypatch.setattr(cli, "publish", lambda **_: pytest.fail("must not publish"))
    monkeypatch.setattr(cli, "record_rejection", lambda **_: pytest.fail("must not persist invalid fixture scope"))
    with pytest.raises(RuntimeError, match=f"reference_{field}"):
        cli.main()
