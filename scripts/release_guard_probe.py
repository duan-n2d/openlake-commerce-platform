"""Check a quiesced fixture boundary and read explicitly pinned Iceberg snapshots."""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import trino.exceptions
from release_guard_seed import business_uuid

from api.repository import AnalyticsRepository
from common.settings import PlatformSettings
from release_guard.provenance import boundary_hash, canonical_reference
from release_guard.store import digest
from release_guard.validate import validate

ROOT = Path(__file__).resolve().parents[1]


def minor(value: object) -> int:
    cents = Decimal(str(value)) * 100
    if cents != cents.to_integral_value():
        raise ValueError("money has sub-cent precision")
    return int(cents)


def utc_day(value: object) -> str:
    if not isinstance(value, datetime):
        raise ValueError("timestamp has unknown type")
    return value.astimezone(UTC).date().isoformat()


def read_reference(settings: PlatformSettings, fixture: dict) -> tuple[dict, str, str]:
    order_map = {business_uuid(row["id"]): row["id"] for row in fixture["orders"]}
    refund_map = {business_uuid(row["id"]): row["id"] for row in fixture["refunds"]}
    with psycopg.connect(settings.postgres_dsn) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        boundary, as_of = conn.execute(
            "SELECT txid_current_snapshot()::text, clock_timestamp()"
        ).fetchone()
        orders = conn.execute(
            "SELECT order_id, order_status, order_total, currency, ordered_at FROM commerce.orders WHERE order_id = ANY(%s)",
            (list(order_map),),
        ).fetchall()
        refunds = conn.execute(
            "SELECT refund_id, order_id, refund_status, amount, currency, refunded_at FROM commerce.release_guard_refunds WHERE refund_id = ANY(%s)",
            (list(refund_map),),
        ).fetchall()
    mapped_orders = [
        {"id": order_map[row[0]], "status": "settled" if row[1] == "paid" else row[1],
         "amount_minor": minor(row[2]), "currency": row[3], "event_date": utc_day(row[4])}
        for row in orders
    ]
    mapped_refunds = [
        {"id": refund_map[row[0]], "order_id": order_map[row[1]], "status": row[2],
         "amount_minor": minor(row[3]), "currency": row[4], "event_date": utc_day(row[5])}
        for row in refunds
    ]
    return {"report_date": fixture["report_date"], "currency": fixture["currency"],
            "orders": mapped_orders, "refunds": mapped_refunds}, boundary, as_of.isoformat()


def query_candidate(repo: AnalyticsRepository, fixture: dict, order_snapshot: int | None, refund_snapshot: int | None) -> dict:
    order_map = {str(business_uuid(row["id"])): row["id"] for row in fixture["orders"]}
    refund_map = {str(business_uuid(row["id"])): row["id"] for row in fixture["refunds"]}
    order_ids = ", ".join(f"'{identifier}'" for identifier in order_map)
    refund_ids = ", ".join(f"'{identifier}'" for identifier in refund_map)
    order_version = f" FOR VERSION AS OF {order_snapshot}" if order_snapshot is not None else ""
    refund_version = f" FOR VERSION AS OF {refund_snapshot}" if refund_snapshot is not None else ""
    orders = repo.query(
        "SELECT order_id, order_status, order_total, currency, ordered_at "  # noqa: S608 - generated UUIDs and integer snapshots
        f"FROM iceberg.silver.orders{order_version} WHERE order_id IN ({order_ids})"
    )
    refunds = repo.query(
        "SELECT refund_id, order_id, refund_status, amount, currency, refunded_at "  # noqa: S608 - generated UUIDs and integer snapshots
        f"FROM iceberg.silver.release_guard_refunds{refund_version} WHERE refund_id IN ({refund_ids})"
    )
    mapped_orders = [
        {"id": order_map[row["order_id"]], "status": "settled" if row["order_status"] == "paid" else row["order_status"],
         "amount_minor": minor(row["order_total"]), "currency": row["currency"], "event_date": utc_day(row["ordered_at"])}
        for row in orders
    ]
    mapped_refunds = [
        {"id": refund_map[row["refund_id"]], "order_id": order_map[row["order_id"]],
         "status": row["refund_status"], "amount_minor": minor(row["amount"]),
         "currency": row["currency"], "event_date": utc_day(row["refunded_at"])}
        for row in refunds
    ]
    return {"report_date": fixture["report_date"], "currency": fixture["currency"],
            "orders": mapped_orders, "refunds": mapped_refunds}


def latest_snapshot(repo: AnalyticsRepository, table: str) -> int:
    if table not in {"orders", "release_guard_refunds"}:
        raise ValueError("unknown snapshot table")
    rows = repo.query(
        f'SELECT snapshot_id FROM iceberg.silver."{table}$snapshots" ORDER BY committed_at DESC LIMIT 1'  # noqa: S608 - table allowlist above
    )
    if len(rows) != 1 or rows[0]["snapshot_id"] is None:
        raise RuntimeError(f"no Iceberg snapshot for {table}")
    return int(rows[0]["snapshot_id"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-txid", type=int, required=True)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--after-evidence", type=Path)
    args = parser.parse_args()
    fixture = json.loads((ROOT / "docs/release-guard/fixture.json").read_text(encoding="utf-8"))
    settings = PlatformSettings()
    reference, pg_snapshot, as_of = read_reference(settings, fixture)
    if args.source_txid <= 0 or int(pg_snapshot.split(":")[0]) <= args.source_txid:
        raise RuntimeError("seed transaction is not behind frozen Postgres snapshot")
    repo = AnalyticsRepository(settings.model_copy(update={"api_cache_ttl_seconds": 0}))
    previous = (
        json.loads(args.after_evidence.read_text(encoding="utf-8"))
        if args.after_evidence else None
    )
    deadline = time.monotonic() + args.timeout
    last_error = "not queried"
    while time.monotonic() < deadline:
        try:
            live = query_candidate(repo, fixture, None, None)
            report = validate(reference, live, "v2")
            advanced = True
            if previous:
                advanced = (
                    latest_snapshot(repo, "orders") != int(previous["order_snapshot_id"])
                    and latest_snapshot(repo, "release_guard_refunds") != int(previous["refund_snapshot_id"])
                )
            if report["passed"] and advanced:
                break
            last_error = "snapshots have not both advanced" if not advanced else json.dumps(report)
        except (trino.exceptions.Error, ValueError, KeyError) as exc:
            last_error = str(exc)
        time.sleep(2)
    else:
        raise TimeoutError(f"bounded fixture ingestion incomplete: {last_error}")
    order_snapshot = latest_snapshot(repo, "orders")
    refund_snapshot = latest_snapshot(repo, "release_guard_refunds")
    pinned = query_candidate(repo, fixture, order_snapshot, refund_snapshot)
    report = validate(reference, pinned, "v2")
    frozen = canonical_reference(reference)
    result = {
        "source_txid": args.source_txid, "postgres_snapshot": pg_snapshot, "as_of": as_of,
        "reference": frozen, "reference_hash": digest(frozen),
        "order_snapshot_id": order_snapshot, "refund_snapshot_id": refund_snapshot,
        "reference_order_keys": sorted(row["id"] for row in reference["orders"]),
        "reference_refund_keys": sorted(row["id"] for row in reference["refunds"]),
        "candidate_order_keys": sorted(row["id"] for row in pinned["orders"]),
        "candidate_refund_keys": sorted(row["id"] for row in pinned["refunds"]),
        "validation": report,
    }
    result["boundary_hash"] = boundary_hash(result, frozen)
    print(json.dumps(result, default=str))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
