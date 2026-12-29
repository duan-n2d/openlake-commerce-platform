"""Receipt inquiry tests: no pointer mutation or dependency on source reads."""

import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from release_guard import store


def test_receipt_reports_original_and_current_pointer(monkeypatch):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchone.return_value = ("PUBLISH", "a", "b", 1, 2, "c", 3)
    monkeypatch.setattr(store.psycopg, "connect", lambda *_: conn)
    result = store.lookup_receipt(request_id="r", expected_action="PUBLISH",
                                  expected_release_id="b", settings=SimpleNamespace(postgres_dsn="mock"))
    assert result == {"status": "POINTER_RECEIPT", "request_id": "r", "action": "PUBLISH",
                      "from_release_id": "a", "to_release_id": "b", "from_generation": 1,
                      "to_generation": 2, "current_release_id": "c", "current_generation": 3,
                      "target_verified": True}
    assert conn.read_only is True
    conn.execute.assert_called_once()
    assert conn.execute.call_args.args[1] == ("r",)


@pytest.mark.parametrize("action,target", [("ROLLBACK", "b"), ("PUBLISH", "other")])
def test_receipt_refuses_conflicting_intent(monkeypatch, action, target):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchone.return_value = ("PUBLISH", "a", "b", 1, 2, "b", 2)
    monkeypatch.setattr(store.psycopg, "connect", lambda *_: conn)
    with pytest.raises(ValueError, match="receipt does not match"):
        store.lookup_receipt(request_id="r", expected_action=action, expected_release_id=target,
                             settings=SimpleNamespace(postgres_dsn="mock"))


def test_absent_receipt_is_not_permission_to_publish(monkeypatch):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchone.return_value = (None, None, None, None, None, "a", 1)
    monkeypatch.setattr(store.psycopg, "connect", lambda *_: conn)
    result = store.lookup_receipt(request_id="r", expected_action="PUBLISH",
                                  settings=SimpleNamespace(postgres_dsn="mock"))
    assert result == {"status": "NO_POINTER_RECEIPT", "request_id": "r",
                      "current_release_id": "a", "current_generation": 1}


def test_cli_receipt_does_not_consult_source(monkeypatch, capsys):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import release_guard_cli as cli
    monkeypatch.setattr(cli, "candidate_inputs", lambda *_: pytest.fail("source read"))
    monkeypatch.setattr(cli, "publish", lambda **_: pytest.fail("publish"))
    monkeypatch.setattr(cli, "lookup_receipt", lambda **kw: kw)
    monkeypatch.setattr(sys, "argv", ["release_guard_cli.py", "receipt", "--request-id", "r",
                                    "--for-action", "publish", "--target-release-id", "b"])
    cli.main()
    assert json.loads(capsys.readouterr().out) == {
        "request_id": "r", "expected_action": "PUBLISH", "expected_release_id": "b"}
