"""Execute portable mart SQL against fixtures; services and dbt are not required."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

MODELS = Path(__file__).resolve().parents[2] / "dbt" / "models" / "marts"


def run_model(conn: sqlite3.Connection, name: str) -> list[dict[str, object]]:
    sql = (MODELS / f"{name}.sql").read_text(encoding="utf-8")
    sql = re.sub(r"\{\{ ref\('([a-z_]+)'\) \}\}", r"\1", sql)
    conn.row_factory = sqlite3.Row
    return [dict(row) for row in conn.execute(sql).fetchall()]


def test_customer_revenue_is_independent_of_activity_count() -> None:
    with sqlite3.connect(":memory:") as conn:
        conn.executescript("""
            create table dim_customer (
                customer_id text, email text, full_name text, loyalty_tier text,
                city text, state text
            );
            insert into dim_customer values
                ('buyer', 'a@example.com', 'A', 'gold', 'SF', 'CA'),
                ('inactive', 'b@example.com', 'B', 'bronze', 'SF', 'CA'),
                ('visitor', 'c@example.com', 'C', 'bronze', 'SF', 'CA'),
                ('offline', 'd@example.com', 'D', 'silver', 'SF', 'CA');
            create table fact_order (
                customer_id text, order_id text, captured_revenue numeric, order_date text
            );
            insert into fact_order values
                ('buyer', 'o1', 100, '2026-01-01'),
                ('buyer', 'o2', 100, '2026-01-02'),
                ('offline', 'o3', 50, '2026-01-03');
            create table fact_clickstream (
                customer_id text, session_id text, occurred_at text
            );
            insert into fact_clickstream values
                ('buyer', 's1', '2026-01-01'),
                ('buyer', 's1', '2026-01-02'),
                ('buyer', 's2', '2026-01-03'),
                ('visitor', 's3', '2026-01-04');
        """)
        rows = {row["customer_id"]: row for row in run_model(conn, "mart_customer_360")}
    assert len(rows) == 4
    assert rows["buyer"]["lifetime_revenue"] == 200
    assert rows["buyer"]["lifetime_orders"] == 2
    assert rows["buyer"]["known_sessions"] == 2
    assert rows["buyer"]["last_activity_at"] == "2026-01-03"
    assert rows["inactive"]["lifetime_orders"] == 0
    assert rows["inactive"]["last_order_date"] is None
    assert rows["visitor"]["lifetime_revenue"] == 0
    assert rows["visitor"]["known_sessions"] == 1
    assert rows["offline"]["lifetime_revenue"] == 50
    assert rows["offline"]["known_sessions"] == 0


def test_campaign_conversion_counts_sessions_with_a_purchase() -> None:
    with sqlite3.connect(":memory:") as conn:
        conn.executescript("""
            create table dim_campaign (
                campaign_id text, campaign_code text, channel text, campaign_name text
            );
            insert into dim_campaign values
                ('c1', 'LAUNCH', 'email', 'Launch'), ('c2', 'EMPTY', 'email', 'Empty');
            create table fact_clickstream (campaign_id text, session_id text, event_type text);
            insert into fact_clickstream values
                ('c1', 's1', 'product_view'), ('c1', 's1', 'purchase'),
                ('c1', 's1', 'purchase'), ('c1', 's2', 'product_view'),
                (null, 's3', 'purchase');
            create table fact_order (campaign_id text, captured_revenue numeric);
            insert into fact_order values ('c1', 100), ('c1', 50);
        """)
        rows = {row["campaign_id"]: row for row in run_model(conn, "mart_campaign_performance")}
    assert rows["c1"]["conversions"] == 1
    assert rows["c1"]["sessions"] == 2
    assert rows["c1"]["conversion_rate"] == 0.5
    assert rows["c1"]["attributed_revenue"] == 150
    assert rows["c2"]["sessions"] == 0
    assert rows["c2"]["conversion_rate"] is None
