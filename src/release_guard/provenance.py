"""Bind a release candidate to the source rows frozen by its probe."""

from __future__ import annotations

from typing import Any

from release_guard.store import digest


def canonical_reference(reference: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(reference, dict) or not {"report_date", "currency", "orders", "refunds"} <= reference.keys():
        raise ValueError("frozen reference has an unknown schema")
    result = {"report_date": reference["report_date"], "currency": reference["currency"]}
    for name in ("orders", "refunds"):
        rows = reference[name]
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows):
            raise ValueError(f"frozen reference {name} has an unknown schema")
        result[name] = sorted(rows, key=lambda row: row["id"])
    return result


def boundary_hash(evidence: dict[str, Any], reference: dict[str, Any]) -> str:
    return digest({
        "source_txid": evidence["source_txid"],
        "postgres_snapshot": evidence["postgres_snapshot"],
        "as_of": evidence["as_of"],
        "reference": reference,
    })


def frozen_reference(evidence: dict[str, Any], live_reference: dict[str, Any]) -> tuple[dict[str, Any], str]:
    if not {"reference", "reference_hash", "boundary_hash"} <= evidence.keys():
        raise ValueError("probe evidence has no frozen reference/boundary hashes; rerun probe")
    reference = canonical_reference(evidence["reference"])
    reference_hash = digest(reference)
    if evidence["reference_hash"] != reference_hash:
        raise ValueError("frozen reference hash does not match probe evidence")
    if evidence["boundary_hash"] != boundary_hash(evidence, reference):
        raise ValueError("frozen source boundary hash does not match probe evidence")
    if digest(canonical_reference(live_reference)) != reference_hash:
        raise ValueError("source fixture rows changed after probe; rerun probe")
    return reference, reference_hash
