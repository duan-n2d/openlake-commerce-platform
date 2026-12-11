from __future__ import annotations

from copy import deepcopy

import pytest

from release_guard.fixture import calculate, load


def test_independent_golden_values() -> None:
    fixture, expected = load()
    assert len(fixture["orders"]) + len(fixture["refunds"]) == 10
    assert [row["id"] for row in fixture["orders"]] == expected["order_ids"]
    assert [row["id"] for row in fixture["refunds"]] == expected["refund_ids"]
    assert sum(row["amount_minor"] for row in fixture["orders"]) == expected["gross_minor"]
    assert sum(row["amount_minor"] for row in fixture["refunds"]) == expected["refunds_v1_minor"]
    assert sum(row["amount_minor"] for row in fixture["refunds"] if row["status"] == "completed") == expected["refunds_v2_minor"]
    assert calculate(fixture, "v1") == expected["r1_v1_net_minor"]
    assert calculate(fixture, "v2") == expected["r2_v2_net_minor"]
    missing = deepcopy(fixture)
    missing["refunds"] = [row for row in missing["refunds"] if row["id"] != "F1"]
    assert calculate(missing, "v2") == expected["missing_f1_candidate_minor"]


@pytest.mark.parametrize("bad", [1.2, "100", None, True])
def test_money_must_be_integer(bad: object) -> None:
    fixture, _ = load()
    fixture["orders"][0]["amount_minor"] = bad
    with pytest.raises(ValueError, match="money"):
        calculate(fixture, "v1")


def test_currency_scope_is_explicit() -> None:
    fixture, _ = load()
    fixture["currency"] = "EUR"
    with pytest.raises(ValueError, match="scope"):
        calculate(fixture, "v2")


def test_mixed_currency_is_rejected() -> None:
    fixture, _ = load()
    fixture["orders"][0]["currency"] = "EUR"
    with pytest.raises(ValueError, match="mixed day or currency"):
        calculate(fixture, "v2")
