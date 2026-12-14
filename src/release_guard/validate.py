"""Fail-closed checks over one bounded set of source and pinned candidate keys."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

ORDER_FIELDS = frozenset({"id", "status", "amount_minor", "event_date", "currency"})
REFUND_FIELDS = frozenset({"id", "order_id", "status", "amount_minor", "event_date", "currency"})



def _valid_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _normalized(rows: list[dict[str, Any]], kind: str) -> tuple[dict[str, dict[str, Any]], list[str]]:
    required = ORDER_FIELDS if kind == "orders" else REFUND_FIELDS
    accepted = {"settled"} if kind == "orders" else {"completed", "pending"}
    by_id: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or not required <= row.keys():
            errors.append(f"{kind}: incompatible schema or missing required field")
            continue
        identifier = row["id"]
        amount = row["amount_minor"]
        if not isinstance(identifier, str) or not identifier:
            errors.append(f"{kind}: invalid business ID")
            continue
        if type(amount) is not int or amount < 0:
            errors.append(f"{kind}/{identifier}: money is not nonnegative integer minor units")
            continue
        status = row["status"]
        if not isinstance(status, str) or status not in accepted:
            errors.append(f"{kind}/{identifier}: invalid or unknown status")
            continue
        if kind == "refunds" and (not isinstance(row["order_id"], str) or not row["order_id"]):
            errors.append(f"{kind}/{identifier}: invalid order reference")
            continue
        canonical = {key: row[key] for key in required}
        prior = by_id.get(identifier)
        if prior is not None and prior != canonical:
            errors.append(f"{kind}/{identifier}: conflicting duplicate business ID")
        else:
            by_id[identifier] = canonical
    return by_id, errors


def validate(reference: dict[str, Any], candidate: dict[str, Any], version: str) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, expected: Any, actual: Any) -> None:
        checks.append({"name": name, "passed": bool(ok), "expected": expected, "actual": actual})

    if not isinstance(version, str) or version not in {"v1", "v2"}:
        check("formula_version", False, "v1 or v2", version)
        return {"passed": False, "checks": checks}
    for name, batch in (("reference", reference), ("candidate", candidate)):
        if not isinstance(batch, dict) or any(key not in batch for key in ("report_date", "currency", "orders", "refunds")):
            check(f"{name}_schema", False, "date, currency, orders, refunds", "missing")
            return {"passed": False, "checks": checks}
        if not isinstance(batch["orders"], list) or not isinstance(batch["refunds"], list):
            check(f"{name}_schema", False, "list inputs", "incompatible")
            return {"passed": False, "checks": checks}
        if not _valid_date(batch["report_date"]):
            check(f"{name}_report_date", False, "valid YYYY-MM-DD UTC reporting date", "invalid")
        currency = batch["currency"]
        if not isinstance(currency, str) or re.fullmatch(r"[A-Z]{3}", currency) is None:
            check(f"{name}_currency", False, "three uppercase ASCII letters", "invalid")
    if checks:
        return {"passed": False, "checks": checks}
    check("scope", reference["report_date"] == candidate["report_date"] and reference["currency"] == candidate["currency"],
          [reference["report_date"], reference["currency"]], [candidate["report_date"], candidate["currency"]])
    normalized: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for name, batch in (("reference", reference), ("candidate", candidate)):
        normalized[name] = {}
        for kind in ("orders", "refunds"):
            rows, errors = _normalized(batch[kind], kind)
            normalized[name][kind] = rows
            check(f"{name}_{kind}_contract", not errors, "valid unique keys and exact money", errors[:5])
            check(f"{name}_{kind}_nonempty", bool(rows), "at least one row", len(rows))
            wrong_scope = sorted(
                row_id for row_id, row in rows.items()
                if row["event_date"] != batch["report_date"] or row["currency"] != batch["currency"]
            )
            check(f"{name}_{kind}_scope", not wrong_scope, [], wrong_scope[:5])
        orphan_ids = sorted(
            row_id for row_id, row in normalized[name]["refunds"].items()
            if row["order_id"] not in normalized[name]["orders"]
        )
        check(f"{name}_refund_references", not orphan_ids, [], orphan_ids[:5])
    for kind in ("orders", "refunds"):
        ref_rows = normalized["reference"][kind]
        candidate_rows = normalized["candidate"][kind]
        missing = sorted(ref_rows.keys() - candidate_rows.keys())
        unexpected = sorted(candidate_rows.keys() - ref_rows.keys())
        check(f"{kind}_key_parity", not missing and not unexpected,
              {"count": len(ref_rows), "ids": sorted(ref_rows)},
              {"count": len(candidate_rows), "missing": missing[:5], "unexpected": unexpected[:5]})
        differences = sorted(
            key for key in ref_rows.keys() & candidate_rows.keys()
            if ref_rows[key] != candidate_rows[key]
        )
        check(f"{kind}_payload_parity", not differences, [], differences[:5])

    def totals(batch: dict[str, dict[str, dict[str, Any]]]) -> dict[str, int]:
        gross = sum(row["amount_minor"] for row in batch["orders"].values())
        refunds = sum(
            row["amount_minor"] for row in batch["refunds"].values()
            if version == "v1" or row["status"] == "completed"
        )
        return {"gross_minor": gross, "refund_minor": refunds, "net_minor": gross - refunds}

    ref_total = totals(normalized["reference"])
    candidate_total = totals(normalized["candidate"])
    check("exact_totals", ref_total == candidate_total, ref_total, candidate_total)
    return {"passed": all(item["passed"] for item in checks), "checks": checks}
