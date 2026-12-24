"""Offline contract checks for cross-action request reuse (no database)."""
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from release_guard import store


@pytest.mark.parametrize(("action", "prior"), [
    ("publish", "ROLLBACK"), ("rollback", "PUBLISH"),
    ("reject", "PUBLISH"), ("reject", "ROLLBACK"), ("rollback", "REJECTED"),
])
def test_request_id_is_action_specific(monkeypatch, action, prior):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    queries = []

    def execute(sql, params=()):
        queries.append(sql)
        cursor = MagicMock()
        if "pg_advisory_xact_lock" in sql:
            return cursor
        if "SELECT action, to_release_id" in sql:
            cursor.fetchone.return_value = None if prior == "REJECTED" else (prior, "r1")
        elif "SELECT to_release_id, to_generation" in sql:
            cursor.fetchone.return_value = None if prior == "REJECTED" else ("r1", 1)
        elif "AND status = 'REJECTED'" in sql:
            cursor.fetchone.return_value = (1,) if prior == "REJECTED" else None
        elif "SELECT candidate_id, status" in sql:
            cursor.fetchone.return_value = None
        elif "SELECT release_id, generation" in sql:
            cursor.fetchone.return_value = ("r1", 1)
        else:
            pytest.fail(f"unexpected side effect or query: {sql}")
        return cursor

    conn.execute.side_effect = execute
    monkeypatch.setattr(store.psycopg, "connect", lambda *_: conn)
    settings = SimpleNamespace(postgres_dsn="mock")
    with pytest.raises(ValueError, match="request ID already used"):
        if action == "rollback":
            store.rollback(request_id="existing", target_release_id="r1", expected_generation=1, settings=settings)
        elif action == "publish":
            store.publish(request_id="existing", candidate_id="r1", report_date=date(2026, 12, 11),
                          currency="USD", formula_version="v2", definition_hash="definition",
                          source_boundary="boundary", as_of=datetime.fromisoformat("2026-12-11T12:00:00+00:00"),
                          order_snapshot_id=1, refund_snapshot_id=2, net_revenue_minor=35000,
                          checks=[{"name": "valid", "passed": True}], expected_generation=1, settings=settings)
        else:
            store.record_rejection(request_id="existing", candidate_id="r1", report_date=date(2026, 12, 11),
                                   currency="USD", checks=[{"name": "invalid", "passed": False}], settings=settings)
    assert "pg_advisory_xact_lock" in queries[0]
    assert not any("INSERT" in sql or "UPDATE" in sql for sql in queries)
