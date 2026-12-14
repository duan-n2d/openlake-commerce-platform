from __future__ import annotations

from copy import deepcopy

import pytest

from release_guard.fixture import load
from release_guard.validate import validate


def failed_names(report: dict) -> set[str]:
    return {check["name"] for check in report["checks"] if not check["passed"]}


def test_valid_v1_v2_and_identical_redelivery() -> None:
    fixture, _ = load()
    assert validate(fixture, fixture, "v1")["passed"]
    assert validate(fixture, fixture, "v2")["passed"]
    redelivered = deepcopy(fixture)
    redelivered["refunds"].append(deepcopy(redelivered["refunds"][0]))
    assert validate(fixture, redelivered, "v2")["passed"]


def test_missing_f1_rejects_with_key_and_total_discrepancy() -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    candidate["refunds"] = [row for row in candidate["refunds"] if row["id"] != "F1"]
    report = validate(fixture, candidate, "v2")
    assert {"refunds_key_parity", "exact_totals"} <= failed_names(report)
    exact = next(check for check in report["checks"] if check["name"] == "exact_totals")
    assert exact["expected"]["net_minor"] == 35000
    assert exact["actual"]["net_minor"] == 37000


def test_conflicting_duplicate_rejects() -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    duplicate = deepcopy(candidate["refunds"][0])
    duplicate["amount_minor"] = 3000
    candidate["refunds"].append(duplicate)
    assert "candidate_refunds_contract" in failed_names(validate(fixture, candidate, "v2"))


def test_incompatible_money_schema_rejects() -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    candidate["refunds"][0]["amount_minor"] = "20.00"
    assert "candidate_refunds_contract" in failed_names(validate(fixture, candidate, "v2"))


def test_equal_total_different_ids_rejects() -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    candidate["refunds"][0]["id"] = "F9"
    report = validate(fixture, candidate, "v2")
    assert "refunds_key_parity" in failed_names(report)
    assert "exact_totals" not in failed_names(report)


def test_empty_and_unknown_status_fail_closed() -> None:
    fixture, _ = load()
    empty = deepcopy(fixture)
    empty["orders"] = []
    empty["refunds"] = []
    assert not validate(empty, empty, "v1")["passed"]
    bad = deepcopy(fixture)
    bad["refunds"][0]["status"] = "unknown"
    assert "candidate_refunds_contract" in failed_names(validate(fixture, bad, "v2"))


def test_mixed_currency_rejected() -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    candidate["orders"][0]["currency"] = "EUR"
    assert "candidate_orders_scope" in failed_names(validate(fixture, candidate, "v2"))


@pytest.mark.parametrize("bad_status", [None, 123, [], {}, ["completed"]])
def test_malformed_status_returns_contract_failure(bad_status: object) -> None:
    fixture, _ = load()
    candidate = deepcopy(fixture)
    candidate["refunds"][0]["status"] = bad_status
    report = validate(fixture, candidate, "v2")
    assert report["passed"] is False
    assert "candidate_refunds_contract" in failed_names(report)


@pytest.mark.parametrize(
    ("field", "row_field", "value"),
    [
        ("report_date", "event_date", "2026-02-30"),
        ("report_date", "event_date", "20261211"),
        ("report_date", "event_date", None),
        ("currency", "currency", "usd"),
        ("currency", "currency", "US$"),
        ("currency", "currency", ["USD"]),
    ],
)
def test_matching_but_invalid_scope_never_passes(field: str, row_field: str, value: object) -> None:
    batch, _ = load()
    batch[field] = value
    for row in batch["orders"] + batch["refunds"]:
        row[row_field] = value
    report = validate(batch, deepcopy(batch), "v2")
    assert report["passed"] is False
    assert failed_names(report) == {f"reference_{field}", f"candidate_{field}"}
