"""Emit identical CDC updates for only the ten synthetic fixture business keys."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from release_guard_seed import business_uuid

from common.settings import PlatformSettings

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    fixture = json.loads((ROOT / "docs/release-guard/fixture.json").read_text(encoding="utf-8"))
    order_ids = [business_uuid(row["id"]) for row in fixture["orders"]]
    refund_ids = [business_uuid(row["id"]) for row in fixture["refunds"]]
    started_at = datetime.now(UTC).isoformat()
    with psycopg.connect(PlatformSettings().postgres_dsn) as conn:
        with conn.transaction():
            orders = conn.execute(
                "UPDATE commerce.orders SET order_total = order_total WHERE order_id = ANY(%s) RETURNING order_id",
                (order_ids,),
            ).fetchall()
            refunds = conn.execute(
                "UPDATE commerce.release_guard_refunds SET amount = amount WHERE refund_id = ANY(%s) RETURNING refund_id",
                (refund_ids,),
            ).fetchall()
            if {row[0] for row in orders} != set(order_ids) or {row[0] for row in refunds} != set(refund_ids):
                raise RuntimeError("bounded replay keys are incomplete")
            txid = conn.execute("SELECT txid_current()").fetchone()[0]
    print(json.dumps({"source_txid": txid, "started_at": started_at,
                      "order_keys": [row["id"] for row in fixture["orders"]],
                      "refund_keys": [row["id"] for row in fixture["refunds"]],
                      "event": "identical payload CDC updates on stable fixture keys"}))


if __name__ == "__main__":
    main()
