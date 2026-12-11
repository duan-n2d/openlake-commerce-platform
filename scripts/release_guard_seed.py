"""Load only the versioned ten-row fixture into an isolated local source database."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

import psycopg

from common.settings import PlatformSettings

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = UUID("ac17e761-371f-4fea-a8ca-717b4c3f2011")


def business_uuid(identifier: str) -> UUID:
    return uuid5(NAMESPACE, f"openlake-release-guard-20261211/{identifier}")


def exact_decimal(minor: int) -> Decimal:
    if type(minor) is not int or minor < 0:
        raise ValueError("fixture money must be nonnegative integer minor units")
    return (Decimal(minor) / Decimal(100)).quantize(Decimal("0.01"))


def main() -> None:
    fixture = json.loads((ROOT / "docs/release-guard/fixture.json").read_text(encoding="utf-8"))
    if fixture["report_date"] != "2026-12-11" or fixture["currency"] != "USD":
        raise ValueError("fixture scope changed")
    rows = [*fixture["orders"], *fixture["refunds"]]
    if len(rows) != 10 or len({row["id"] for row in rows}) != 10:
        raise ValueError("expected ten unique fixture rows")
    if any(row["event_date"] != fixture["report_date"] or row["currency"] != "USD" for row in rows):
        raise ValueError("mixed fixture date/currency")
    event_time = datetime.combine(datetime.fromisoformat(fixture["report_date"]).date(), time(12), tzinfo=UTC)
    settings = PlatformSettings()
    with psycopg.connect(settings.postgres_dsn) as conn:
        with conn.transaction():
            customer_id = conn.execute(
                "SELECT customer_id FROM commerce.customers ORDER BY customer_id LIMIT 1"
            ).fetchone()
            if customer_id is None:
                raise RuntimeError("source customer seed missing")
            for row in fixture["orders"]:
                if row["status"] != "settled":
                    raise ValueError("only settled fixture orders map to source paid")
                conn.execute(
                    """
                    INSERT INTO commerce.orders
                        (order_id, customer_id, order_status, order_total, currency, ordered_at)
                    VALUES (%s, %s, 'paid', %s, %s, %s)
                    ON CONFLICT (order_id) DO UPDATE SET
                        order_status = EXCLUDED.order_status,
                        order_total = EXCLUDED.order_total,
                        currency = EXCLUDED.currency,
                        ordered_at = EXCLUDED.ordered_at
                    WHERE (commerce.orders.order_status, commerce.orders.order_total,
                           commerce.orders.currency, commerce.orders.ordered_at)
                       IS DISTINCT FROM
                          (EXCLUDED.order_status, EXCLUDED.order_total,
                           EXCLUDED.currency, EXCLUDED.ordered_at)
                    """,
                    (business_uuid(row["id"]), customer_id[0], exact_decimal(row["amount_minor"]), row["currency"], event_time),
                )
            for row in fixture["refunds"]:
                if row["status"] not in {"completed", "pending"}:
                    raise ValueError("unknown fixture refund status")
                conn.execute(
                    """
                    INSERT INTO commerce.release_guard_refunds
                        (refund_id, order_id, refund_status, amount, currency, refunded_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (refund_id) DO UPDATE SET
                        order_id = EXCLUDED.order_id,
                        refund_status = EXCLUDED.refund_status,
                        amount = EXCLUDED.amount,
                        currency = EXCLUDED.currency,
                        refunded_at = EXCLUDED.refunded_at
                    WHERE (commerce.release_guard_refunds.order_id,
                           commerce.release_guard_refunds.refund_status,
                           commerce.release_guard_refunds.amount,
                           commerce.release_guard_refunds.currency,
                           commerce.release_guard_refunds.refunded_at)
                       IS DISTINCT FROM
                          (EXCLUDED.order_id, EXCLUDED.refund_status,
                           EXCLUDED.amount, EXCLUDED.currency, EXCLUDED.refunded_at)
                    """,
                    (business_uuid(row["id"]), business_uuid(row["order_id"]),
                     row["status"], exact_decimal(row["amount_minor"]), row["currency"], event_time),
                )
            txid = conn.execute("SELECT txid_current()").fetchone()[0]
    print(json.dumps({"source_txid": txid, "orders": 5, "refunds": 5, "date": fixture["report_date"], "currency": "USD"}))


if __name__ == "__main__":
    main()
