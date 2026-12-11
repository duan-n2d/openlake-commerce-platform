"""Exact, intentionally small fixture contract independent of warehouse SQL."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "docs/release-guard/fixture.json"
EXPECTED = ROOT / "docs/release-guard/expected.json"


def load() -> tuple[dict, dict]:
    return json.loads(FIXTURE.read_text()), json.loads(EXPECTED.read_text())


def calculate(fixture: dict, version: str) -> int:
    if version not in {"v1", "v2"}:
        raise ValueError("unknown formula version")
    orders = fixture["orders"]
    refunds = fixture["refunds"]
    if fixture["currency"] != "USD" or fixture["report_date"] != "2026-12-11":
        raise ValueError("fixture scope changed")
    if len({row["id"] for row in orders}) != len(orders):
        raise ValueError("duplicate order ID")
    if len({row["id"] for row in refunds}) != len(refunds):
        raise ValueError("duplicate refund ID")
    if any(row["status"] != "settled" for row in orders):
        raise ValueError("unknown order status")
    if any(row["status"] not in {"completed", "pending"} for row in refunds):
        raise ValueError("unknown refund status")
    if any(row["order_id"] not in {item["id"] for item in orders} for row in refunds):
        raise ValueError("orphan refund")
    rows = [*orders, *refunds]
    if any(row.get("event_date") != fixture["report_date"] or row.get("currency") != fixture["currency"] for row in rows):
        raise ValueError("mixed day or currency in fixture")
    if any(type(row["amount_minor"]) is not int or row["amount_minor"] < 0 for row in rows):
        raise ValueError("money must be nonnegative integer minor units")
    gross = sum(row["amount_minor"] for row in orders)
    refund = sum(
        row["amount_minor"]
        for row in refunds
        if version == "v1" or row["status"] == "completed"
    )
    return gross - refund
