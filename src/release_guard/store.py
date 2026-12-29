"""Transactional local publication and rollback for one guarded KPI."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any

import psycopg

from common.settings import PlatformSettings


def digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _lock_request(conn: psycopg.Connection, request_id: str) -> None:
    # Serialize publish, rollback and reject decisions for the same request within the transaction.
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"release_guard:request:{request_id}",),
    )


def _pointer_decision(conn: psycopg.Connection, request_id: str) -> tuple[str, str] | None:
    return conn.execute(
        "SELECT action, to_release_id FROM release_guard.pointer_audit WHERE request_id = %s",
        (request_id,),
    ).fetchone()


def lookup_receipt(
    *, request_id: str, expected_action: str, expected_release_id: str | None = None,
    settings: PlatformSettings | None = None,
) -> dict[str, Any]:
    """Observe a committed pointer decision without retrying or validating source data.

    No receipt is not a failure verdict: a no-op, pending transaction, rejected
    attempt or failed request might have no pointer audit row.
    """
    if not request_id or expected_action not in {"PUBLISH", "ROLLBACK"}:
        raise ValueError("invalid receipt inquiry")
    config = settings or PlatformSettings()
    with psycopg.connect(config.postgres_dsn) as conn:
        conn.read_only = True
        row = conn.execute(
            """
            SELECT a.action, a.from_release_id, a.to_release_id,
                   a.from_generation, a.to_generation, p.release_id, p.generation
            FROM release_guard.current_pointer p
            LEFT JOIN release_guard.pointer_audit a ON a.request_id = %s
            WHERE p.singleton = TRUE
            """,
            (request_id,),
        ).fetchone()
    if row is None:
        raise RuntimeError("release pointer missing")
    action, old, target, previous, committed, current, generation = row
    observed = {"request_id": request_id, "current_release_id": current,
                "current_generation": generation}
    if action is None:
        return {"status": "NO_POINTER_RECEIPT", **observed}
    if action != expected_action or (expected_release_id is not None and target != expected_release_id):
        raise ValueError("receipt does not match expected action or target release")
    return {"status": "POINTER_RECEIPT", **observed, "action": action,
            "from_release_id": old, "to_release_id": target,
            "from_generation": previous, "to_generation": committed,
            "target_verified": expected_release_id is not None}


def _reject_reused_attempt(conn: psycopg.Connection, request_id: str) -> None:
    rejected = conn.execute(
        "SELECT 1 FROM release_guard.attempt_events WHERE attempt_id = %s AND status = 'REJECTED' LIMIT 1",
        (request_id,),
    ).fetchone()
    if rejected:
        raise ValueError("request ID already used for rejected attempt")

def record_rejection(
    *, request_id: str, candidate_id: str, report_date: date, currency: str,
    checks: list[dict[str, Any]], settings: PlatformSettings | None = None,
) -> dict[str, Any]:
    config = settings or PlatformSettings()
    report_id = digest({"candidate_id": candidate_id, "checks": checks})
    with psycopg.connect(config.postgres_dsn) as conn:
        with conn.transaction():
            _lock_request(conn, request_id)
            if _pointer_decision(conn, request_id):
                raise ValueError("request ID already used for pointer decision")
            existing = conn.execute(
                "SELECT candidate_id, status, report_date, currency, report_id FROM release_guard.attempt_events WHERE attempt_id = %s ORDER BY event_id DESC LIMIT 1",
                (request_id,),
            ).fetchone()
            if existing:
                if existing[:4] != (candidate_id, "REJECTED", report_date, currency):
                    raise ValueError("request ID already used for different attempt")
                return {"status": "REJECTED", "candidate_id": candidate_id,
                        "report_id": existing[4], "retry": True}
            conn.execute(
                "INSERT INTO release_guard.validation_reports (report_id, candidate_id, passed, checks) VALUES (%s, %s, FALSE, %s) ON CONFLICT (report_id) DO NOTHING",
                (report_id, candidate_id, json.dumps(checks)),
            )
            conn.execute(
                "INSERT INTO release_guard.attempt_events (attempt_id, candidate_id, report_date, currency, status, report_id) VALUES (%s, %s, %s, %s, 'REJECTED', %s)",
                (request_id, candidate_id, report_date, currency, report_id),
            )
    return {"status": "REJECTED", "candidate_id": candidate_id, "report_id": report_id, "retry": False}


def publish(
    *, request_id: str, candidate_id: str, report_date: date, currency: str,
    formula_version: str, definition_hash: str, source_boundary: str, as_of: datetime,
    order_snapshot_id: int, refund_snapshot_id: int, net_revenue_minor: int,
    checks: list[dict[str, Any]], expected_generation: int,
    settings: PlatformSettings | None = None,
) -> dict[str, Any]:
    if not checks or not all(check["passed"] for check in checks):
        raise ValueError("cannot publish failed or empty validation report")
    if formula_version not in {"v1", "v2"} or type(net_revenue_minor) is not int:
        raise ValueError("invalid release payload")
    config = settings or PlatformSettings()
    release_id = candidate_id
    report_id = digest({"candidate_id": candidate_id, "checks": checks})
    payload_hash = digest({"date": report_date, "currency": currency, "net_revenue_minor": net_revenue_minor})
    with psycopg.connect(config.postgres_dsn) as conn:
        with conn.transaction():
            _lock_request(conn, request_id)
            _reject_reused_attempt(conn, request_id)
            previous_request = _pointer_decision(conn, request_id)
            if previous_request:
                if previous_request != ("PUBLISH", release_id):
                    raise ValueError("request ID already used for different release")
                current = conn.execute(
                    "SELECT release_id, generation FROM release_guard.current_pointer WHERE singleton = TRUE"
                ).fetchone()
                return {"status": "PUBLISHED", "release_id": release_id,
                        "current_release_id": current[0], "generation": current[1], "retry": True}
            pointer = conn.execute(
                "SELECT release_id, generation FROM release_guard.current_pointer WHERE singleton = TRUE FOR UPDATE"
            ).fetchone()
            if pointer is None:
                raise RuntimeError("release pointer missing")
            old_release, generation = pointer
            if generation != expected_generation:
                raise ValueError(f"stale generation: expected {expected_generation}, actual {generation}")
            existing = conn.execute(
                "SELECT payload_hash, validation_report_id FROM release_guard.manifests WHERE release_id = %s",
                (release_id,),
            ).fetchone()
            if existing:
                if existing != (payload_hash, report_id):
                    raise ValueError("release identity conflicts with existing content")
                if old_release == release_id:
                    return {"status": "PUBLISHED", "release_id": release_id, "generation": generation, "retry": True}
            else:
                conn.execute(
                    "INSERT INTO release_guard.validation_reports (report_id, candidate_id, passed, checks) VALUES (%s, %s, TRUE, %s)",
                    (report_id, candidate_id, json.dumps(checks)),
                )
                conn.execute(
                    """
                    INSERT INTO release_guard.manifests
                        (release_id, candidate_id, metric_name, formula_version, definition_hash,
                         source_boundary, as_of, order_snapshot_id, refund_snapshot_id,
                         validation_report_id, payload_hash)
                    VALUES (%s, %s, 'net_revenue', %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (release_id, candidate_id, formula_version, definition_hash, source_boundary,
                     as_of, str(order_snapshot_id), str(refund_snapshot_id), report_id, payload_hash),
                )
                conn.execute(
                    "INSERT INTO release_guard.serving_rows (release_id, report_date, currency, net_revenue_minor) VALUES (%s, %s, %s, %s)",
                    (release_id, report_date, currency, net_revenue_minor),
                )
            checked = conn.execute(
                """
                SELECT r.passed, r.candidate_id, s.net_revenue_minor
                FROM release_guard.manifests m
                JOIN release_guard.validation_reports r ON r.report_id = m.validation_report_id
                JOIN release_guard.serving_rows s ON s.release_id = m.release_id
                WHERE m.release_id = %s AND s.report_date = %s AND s.currency = %s
                  AND m.validation_report_id = %s AND m.payload_hash = %s
                """,
                (release_id, report_date, currency, report_id, payload_hash),
            ).fetchone()
            if checked != (True, candidate_id, net_revenue_minor):
                raise RuntimeError("manifest/report/serving row mismatch")
            updated = conn.execute(
                "UPDATE release_guard.current_pointer SET release_id = %s, generation = generation + 1, changed_at = now(), last_published_at = now() WHERE singleton = TRUE AND generation = %s RETURNING generation",
                (release_id, expected_generation),
            ).fetchone()
            if updated is None:
                raise ValueError("stale generation during pointer switch")
            conn.execute(
                "INSERT INTO release_guard.pointer_audit (request_id, action, from_release_id, to_release_id, from_generation, to_generation) VALUES (%s, 'PUBLISH', %s, %s, %s, %s)",
                (request_id, old_release, release_id, generation, updated[0]),
            )
            conn.execute(
                "INSERT INTO release_guard.attempt_events (attempt_id, candidate_id, report_date, currency, status, report_id) VALUES (%s, %s, %s, %s, 'PUBLISHED', %s)",
                (request_id, candidate_id, report_date, currency, report_id),
            )
    return {"status": "PUBLISHED", "release_id": release_id, "generation": updated[0], "retry": False}


def rollback(*, request_id: str, target_release_id: str, expected_generation: int,
             settings: PlatformSettings | None = None) -> dict[str, Any]:
    config = settings or PlatformSettings()
    with psycopg.connect(config.postgres_dsn) as conn:
        with conn.transaction():
            _lock_request(conn, request_id)
            _reject_reused_attempt(conn, request_id)
            previous_request = _pointer_decision(conn, request_id)
            if previous_request:
                if previous_request != ("ROLLBACK", target_release_id):
                    raise ValueError("request ID already used for different rollback")
                current = conn.execute(
                    "SELECT release_id, generation FROM release_guard.current_pointer WHERE singleton = TRUE"
                ).fetchone()
                return {"status": "ROLLED_BACK", "release_id": target_release_id,
                        "current_release_id": current[0], "generation": current[1], "retry": True}
            pointer = conn.execute(
                "SELECT release_id, generation FROM release_guard.current_pointer WHERE singleton = TRUE FOR UPDATE"
            ).fetchone()
            if pointer is None:
                raise RuntimeError("release pointer missing")
            old_release, generation = pointer
            if generation != expected_generation:
                raise ValueError(f"stale generation: expected {expected_generation}, actual {generation}")
            published = conn.execute(
                "SELECT 1 FROM release_guard.pointer_audit WHERE action = 'PUBLISH' AND to_release_id = %s LIMIT 1",
                (target_release_id,),
            ).fetchone()
            if not published:
                raise ValueError("rollback target was never published")
            if old_release == target_release_id:
                return {"status": "ROLLED_BACK", "release_id": target_release_id,
                        "generation": generation, "retry": True}
            updated = conn.execute(
                "UPDATE release_guard.current_pointer SET release_id = %s, generation = generation + 1, changed_at = now() WHERE singleton = TRUE AND generation = %s RETURNING generation",
                (target_release_id, expected_generation),
            ).fetchone()
            if updated is None:
                raise ValueError("stale generation during rollback")
            conn.execute(
                "INSERT INTO release_guard.pointer_audit (request_id, action, from_release_id, to_release_id, from_generation, to_generation) VALUES (%s, 'ROLLBACK', %s, %s, %s, %s)",
                (request_id, old_release, target_release_id, generation, updated[0]),
            )
    return {"status": "ROLLED_BACK", "release_id": target_release_id,
            "generation": updated[0], "retry": False}
