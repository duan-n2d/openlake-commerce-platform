"""Read one active release and its latest attempt from one Postgres statement."""

from __future__ import annotations

from datetime import date
from typing import Any

import psycopg
from psycopg.rows import dict_row

from common.settings import PlatformSettings

READ_SQL = """
SELECT p.generation, m.release_id, m.formula_version, m.as_of,
       s.currency, s.net_revenue_minor,
       a.status AS latest_attempt_status, a.candidate_id AS latest_candidate_id,
       a.created_at AS latest_attempt_at,
       p.last_published_at, audit.action AS pointer_action
FROM release_guard.current_pointer AS p
LEFT JOIN release_guard.manifests AS m ON m.release_id = p.release_id
LEFT JOIN release_guard.serving_rows AS s
  ON s.release_id = m.release_id AND s.report_date = %(report_date)s
 AND s.currency = %(currency)s
LEFT JOIN LATERAL (
    SELECT e.status, e.candidate_id, e.created_at
    FROM release_guard.attempt_events AS e
    WHERE e.report_date = %(report_date)s AND e.currency = %(currency)s
    ORDER BY e.event_id DESC LIMIT 1
) AS a ON TRUE
LEFT JOIN release_guard.pointer_audit AS audit
  ON audit.to_generation = p.generation
WHERE p.singleton = TRUE
"""


def read_net_revenue(report_date: date, currency: str, settings: PlatformSettings | None = None) -> dict[str, Any]:
    config = settings or PlatformSettings()
    with psycopg.connect(
        host=config.postgres_host,
        port=config.postgres_port,
        dbname=config.postgres_db,
        user=config.postgres_user,
        password=config.postgres_password,
        row_factory=dict_row,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(READ_SQL, {"report_date": report_date, "currency": currency})
            row = cur.fetchone()
    if row is None:
        raise RuntimeError("release pointer missing; run migration")
    if row["release_id"] is None:
        return {
            "state": "no_release", "reason": "No validated release has been published",
            "release_id": None, "formula_version": None, "as_of": None,
            "date": report_date, "currency": currency, "net_revenue_minor": None,
            "generation": row["generation"],
        }
    if row["net_revenue_minor"] is None:
        return {
            "state": "no_data", "reason": "Active release has no row for this date and currency",
            "release_id": row["release_id"], "formula_version": row["formula_version"],
            "as_of": row["as_of"], "date": report_date, "currency": currency,
            "net_revenue_minor": None, "generation": row["generation"],
        }
    fallback = (
        row["latest_attempt_status"] == "REJECTED"
        and row["latest_attempt_at"] is not None
        and (row["last_published_at"] is None or row["latest_attempt_at"] > row["last_published_at"])
    )
    rolled_back = row["pointer_action"] == "ROLLBACK"
    return {
        "state": "fallback" if fallback else "rollback" if rolled_back else "current",
        "reason": "Latest candidate rejected; serving last known good" if fallback else
                  "Previously published release restored" if rolled_back else None,
        "release_id": row["release_id"], "formula_version": row["formula_version"],
        "as_of": row["as_of"], "date": report_date, "currency": row["currency"],
        "net_revenue_minor": row["net_revenue_minor"], "generation": row["generation"],
    }
