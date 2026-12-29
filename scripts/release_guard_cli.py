"""Local-only Release Guard validation, publication and rollback commands."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path

from release_guard_probe import query_candidate, read_reference

from api.repository import AnalyticsRepository
from common.settings import PlatformSettings
from release_guard.provenance import frozen_reference
from release_guard.store import digest, lookup_receipt, publish, record_rejection, rollback
from release_guard.validate import validate

ROOT = Path(__file__).resolve().parents[1]


def candidate_inputs(evidence_path: Path, version: str) -> tuple[dict, dict, dict, dict]:
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    fixture = json.loads((ROOT / "docs/release-guard/fixture.json").read_text(encoding="utf-8"))
    settings = PlatformSettings()
    live_reference, pg_snapshot, _ = read_reference(settings, fixture)
    if int(pg_snapshot.split(":")[0]) <= evidence["source_txid"]:
        raise RuntimeError("source transaction not visible in frozen reference")
    reference, reference_hash = frozen_reference(evidence, live_reference)
    repo = AnalyticsRepository(settings.model_copy(update={"api_cache_ttl_seconds": 0}))
    candidate = query_candidate(
        repo, fixture, int(evidence["order_snapshot_id"]), int(evidence["refund_snapshot_id"])
    )
    lineage = {
        "source_txid": evidence["source_txid"],
        "postgres_snapshot": evidence["postgres_snapshot"],
        "reference_hash": reference_hash,
        "boundary_hash": evidence["boundary_hash"],
        "as_of": evidence["as_of"],
        "order_snapshot_id": evidence["order_snapshot_id"],
        "refund_snapshot_id": evidence["refund_snapshot_id"],
        "formula_version": version,
    }
    return fixture, reference, candidate, lineage


def simulate(candidate: dict, kind: str) -> dict:
    changed = deepcopy(candidate)
    if kind == "missing_f1":
        changed["refunds"] = [row for row in changed["refunds"] if row["id"] != "F1"]
    elif kind == "conflicting_duplicate":
        duplicate = deepcopy(next(row for row in changed["refunds"] if row["id"] == "F1"))
        duplicate["amount_minor"] += 1000
        changed["refunds"].append(duplicate)
    elif kind == "bad_schema":
        next(row for row in changed["refunds"] if row["id"] == "F1")["amount_minor"] = "20.00"
    elif kind == "equal_total_different_ids":
        next(row for row in changed["refunds"] if row["id"] == "F1")["id"] = "F9"
    else:
        raise ValueError("unknown simulation")
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("publish", "attempt"):
        command = sub.add_parser(action)
        command.add_argument("--evidence", type=Path, required=True)
        command.add_argument("--formula", choices=("v1", "v2"), required=True)
        command.add_argument("--request-id", required=True)
        if action == "publish":
            command.add_argument("--expected-generation", type=int, required=True)
        else:
            command.add_argument("--simulate", choices=("missing_f1", "conflicting_duplicate", "bad_schema", "equal_total_different_ids"), required=True)
    rollback_command = sub.add_parser("rollback")
    rollback_command.add_argument("--request-id", required=True)
    rollback_command.add_argument("--target-release-id", required=True)
    rollback_command.add_argument("--expected-generation", type=int, required=True)
    receipt_command = sub.add_parser("receipt", help="Read a recorded pointer decision without retrying")
    receipt_command.add_argument("--request-id", required=True)
    receipt_command.add_argument("--for-action", choices=("publish", "rollback"), required=True)
    receipt_command.add_argument("--target-release-id", help="Expected original target, if known")
    args = parser.parse_args()
    if args.action == "receipt":
        print(json.dumps(lookup_receipt(
            request_id=args.request_id, expected_action=args.for_action.upper(),
            expected_release_id=args.target_release_id,
        )))
        return
    if args.action == "rollback":
        result = rollback(request_id=args.request_id, target_release_id=args.target_release_id,
                          expected_generation=args.expected_generation)
        print(json.dumps(result))
        return
    fixture, reference, candidate, lineage = candidate_inputs(args.evidence, args.formula)
    # Only persist a decision under a valid source fixture scope.
    fixture_report = validate(fixture, fixture, args.formula)
    if not fixture_report["passed"]:
        raise RuntimeError(f"invalid release fixture: {fixture_report['checks']}")
    if args.action == "attempt":
        candidate = simulate(candidate, args.simulate)
    candidate_id = digest({"lineage": lineage, "payload": candidate})
    report = validate(reference, candidate, args.formula)
    expected = json.loads((ROOT / "docs/release-guard/expected.json").read_text(encoding="utf-8"))
    net = next((check["actual"]["net_minor"] for check in report["checks"]
                if check["name"] == "exact_totals"), None)
    golden = expected["r1_v1_net_minor"] if args.formula == "v1" else expected["r2_v2_net_minor"]
    # Early schema rejections have no totals. Preserve their original checks.
    # A report claiming success without totals must still fail the golden check.
    if net is not None or report["passed"]:
        report["checks"].append({"name": "golden_net", "passed": net == golden,
                                 "expected": golden, "actual": net})
    report["passed"] = report["passed"] and all(check["passed"] for check in report["checks"])
    simulated = args.action == "attempt"
    if simulated and report["passed"]:
        raise RuntimeError("simulated bad candidate unexpectedly passed")
    if not report["passed"]:
        result = record_rejection(
            request_id=args.request_id, candidate_id=candidate_id,
            report_date=date.fromisoformat(fixture["report_date"]),
            currency=fixture["currency"], checks=report["checks"],
        )
        result["failed_checks"] = [check["name"] for check in report["checks"] if not check["passed"]]
        print(json.dumps(result))
        if not simulated:
            raise SystemExit(1)
        return
    formulas = json.loads((ROOT / "docs/release-guard/formulas.json").read_text(encoding="utf-8"))
    result = publish(
        request_id=args.request_id, candidate_id=candidate_id,
        report_date=date.fromisoformat(fixture["report_date"]), currency=fixture["currency"],
        formula_version=args.formula, definition_hash=digest(formulas[args.formula]),
        source_boundary=f"txid:{lineage['source_txid']};pg_snapshot:{lineage['postgres_snapshot']};reference_sha256:{lineage['reference_hash']};boundary_sha256:{lineage['boundary_hash']}",
        as_of=datetime.fromisoformat(lineage["as_of"]),
        order_snapshot_id=int(lineage["order_snapshot_id"]),
        refund_snapshot_id=int(lineage["refund_snapshot_id"]),
        net_revenue_minor=net, checks=report["checks"],
        expected_generation=args.expected_generation,
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
