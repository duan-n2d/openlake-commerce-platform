from __future__ import annotations

from copy import deepcopy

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
