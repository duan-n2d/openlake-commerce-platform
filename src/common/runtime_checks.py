"""Live checks for a local OpenLake stack. CDC probes use a disposable customer."""

from __future__ import annotations

import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import uuid4

import psycopg
import requests
import trino.exceptions
from psycopg import sql

from api.repository import AnalyticsRepository
from common.settings import PlatformSettings

TABLE_KEYS = {
    "customers": "customer_id",
    "products": "product_id",
    "inventory": "inventory_id",
    "marketing_campaigns": "campaign_id",
    "orders": "order_id",
    "order_items": "item_id",
    "payments": "payment_id",
    "shipments": "shipment_id",
    "clickstream_events": "event_id",
    "support_tickets": "ticket_id",
}


def wait_for(check: Callable[[], None], label: str, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            check()
            print(f"PASS: {label}", flush=True)
            return
        except (
            AssertionError,
            requests.RequestException,
            trino.exceptions.Error,
            psycopg.Error,
        ) as exc:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{label}: {exc}") from exc
            time.sleep(2)


def get_json(url: str) -> Any:
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()


def check_connector(settings: PlatformSettings) -> None:
    status = get_json(
        f"{settings.debezium_connect_url}/connectors/openlake-postgres-commerce/status"
    )
    assert status["connector"]["state"] == "RUNNING", status
    assert status["tasks"] and all(task["state"] == "RUNNING" for task in status["tasks"]), status


def check_flink(url: str) -> None:
    jobs = [
        job
        for job in get_json(f"{url}/jobs/overview")["jobs"]
        if job["name"] == "openlake-commerce-streaming"
    ]
    running = [job for job in jobs if job["state"] == "RUNNING"]
    assert len(running) == 1, jobs
    checkpoints = get_json(f"{url}/jobs/{running[0]['jid']}/checkpoints")
    assert checkpoints["counts"]["completed"] > 0, checkpoints["counts"]


def check_snapshot(settings: PlatformSettings, repo: AnalyticsRepository) -> None:
    with psycopg.connect(settings.postgres_dsn) as conn:
        for table, key in TABLE_KEYS.items():
            expected = conn.execute(
                sql.SQL("SELECT count(*) FROM commerce.{}").format(sql.Identifier(table))
            ).fetchone()[0]
            row = repo.query(
                f"SELECT count(*) AS n, count(DISTINCT {key}) AS unique_ids "  # noqa: S608 - fixed internal table contracts
                f"FROM iceberg.silver.{table}"
            )[0]
            assert expected > 0 and row["n"] == expected == row["unique_ids"], (
                table,
                expected,
                row,
            )
    assert repo.query("SELECT count(*) AS n FROM iceberg.bronze.raw_cdc_events")[0]["n"] > 0


def check_api(url: str, settings: PlatformSettings, repo: AnalyticsRepository) -> None:
    assert get_json(f"{url}/health")["status"] == "ok"
    expected = repo.daily_revenue()
    actual = get_json(f"{url}/metrics/revenue/daily")
    assert len(actual) == len(expected) and actual, "Daily revenue API is empty or stale"
    for served, stored in zip(actual, expected, strict=True):
        assert str(served["order_date"]) == str(stored["order_date"])
        assert float(served["gross_revenue"]) == float(stored["gross_revenue"])
    for path in ("/metrics/orders/realtime", "/campaigns/performance", "/inventory/risk"):
        result = get_json(f"{url}{path}")
        assert isinstance(result, list), path
    with psycopg.connect(settings.postgres_dsn) as conn:
        customer_id = conn.execute(
            "SELECT customer_id FROM commerce.customers ORDER BY customer_id LIMIT 1"
        ).fetchone()[0]
        expected_gross = conn.execute("SELECT sum(order_total) FROM commerce.orders").fetchone()[0]
        expected_captured = conn.execute(
            "SELECT sum(amount) FROM commerce.payments WHERE payment_status = 'captured'"
        ).fetchone()[0]
    assert sum(Decimal(str(row["gross_revenue"])) for row in actual) == expected_gross
    assert sum(Decimal(str(row["captured_revenue"])) for row in actual) == expected_captured
    profile = get_json(f"{url}/customers/{customer_id}/profile")
    assert profile["customer_id"] == str(customer_id)


def check_cdc_mutations(
    settings: PlatformSettings, repo: AnalyticsRepository, timeout: float
) -> None:
    customer_id = uuid4()
    order_id = uuid4()
    payment_id = uuid4()

    def expect_city(city: str | None) -> None:
        rows = repo.query(
            f"SELECT city FROM iceberg.silver.customers WHERE customer_id = '{customer_id}'"  # noqa: S608 - generated UUID
        )
        assert rows == ([] if city is None else [{"city": city}]), rows

    def expect_realtime_totals() -> None:
        with psycopg.connect(settings.postgres_dsn) as conn:
            count, gross = conn.execute(
                "SELECT count(*), coalesce(sum(order_total), 0) FROM commerce.orders"
            ).fetchone()
            captured = conn.execute(
                "SELECT coalesce(sum(amount), 0) FROM commerce.payments WHERE payment_status = 'captured'"
            ).fetchone()[0]
        row = repo.query("""
            SELECT coalesce(sum(order_count), 0) AS n,
                coalesce(sum(gross_revenue), 0) AS gross,
                coalesce(sum(captured_revenue), 0) AS captured
            FROM iceberg.gold.realtime_order_metrics
        """)[0]
        assert (row["n"], row["gross"], row["captured"]) == (count, gross, captured), row

    try:
        with psycopg.connect(settings.postgres_dsn) as conn:
            conn.execute(
                """
                INSERT INTO commerce.customers (customer_id, email, first_name, last_name, city, state)
                VALUES (%s, %s, 'CDC', 'Probe', 'Inserted', 'CA')
            """,
                (customer_id, f"cdc-{customer_id}@example.com"),
            )
        wait_for(lambda: expect_city("Inserted"), "CDC insert reaches silver exactly once", timeout)
        with psycopg.connect(settings.postgres_dsn) as conn:
            conn.execute(
                """
                INSERT INTO commerce.orders (order_id, customer_id, order_status, order_total, ordered_at)
                VALUES (%s, %s, 'paid', 25, now())
            """,
                (order_id, customer_id),
            )
            conn.execute(
                """
                INSERT INTO commerce.payments (payment_id, order_id, payment_method, payment_status, amount)
                VALUES (%s, %s, 'card', 'captured', 25)
            """,
                (payment_id, order_id),
            )
        wait_for(
            expect_realtime_totals,
            "CDC order and payment reach realtime revenue without fan-out",
            timeout,
        )
        with psycopg.connect(settings.postgres_dsn) as conn:
            conn.execute(
                "UPDATE commerce.customers SET city = 'Updated', updated_at = now() WHERE customer_id = %s",
                (customer_id,),
            )
            conn.execute(
                "UPDATE commerce.payments SET payment_status = 'refunded', updated_at = now() WHERE payment_id = %s",
                (payment_id,),
            )
        wait_for(lambda: expect_city("Updated"), "CDC update replaces the previous row", timeout)
        wait_for(expect_realtime_totals, "Refund retracts captured realtime revenue", timeout)
    finally:
        with psycopg.connect(settings.postgres_dsn) as conn:
            conn.execute("DELETE FROM commerce.payments WHERE payment_id = %s", (payment_id,))
            conn.execute("DELETE FROM commerce.orders WHERE order_id = %s", (order_id,))
            conn.execute("DELETE FROM commerce.customers WHERE customer_id = %s", (customer_id,))
    wait_for(lambda: expect_city(None), "CDC delete removes the silver row", timeout)
    wait_for(expect_realtime_totals, "Deleted order is removed from realtime totals", timeout)


def runtime_check(*, phase: str, cdc: bool, timeout: float, api_url: str, flink_url: str) -> None:
    settings = PlatformSettings()
    repo = AnalyticsRepository(settings.model_copy(update={"api_cache_ttl_seconds": 0}))
    wait_for(lambda: check_connector(settings), "Debezium connector and tasks", timeout)
    wait_for(
        lambda: check_flink(flink_url), "One running Flink job with completed checkpoints", timeout
    )
    wait_for(
        lambda: check_snapshot(settings, repo), "All ten silver snapshots and bronze data", timeout
    )
    if cdc:
        check_cdc_mutations(settings, repo, timeout)
    if phase == "all":
        wait_for(
            lambda: check_api(api_url, settings, repo),
            "Gold API matches lakehouse and source revenue",
            timeout,
        )
