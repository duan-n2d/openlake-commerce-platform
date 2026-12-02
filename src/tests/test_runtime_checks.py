from __future__ import annotations

from unittest.mock import Mock

import pytest

from common.runtime_checks import check_connector, check_flink, wait_for
from common.settings import PlatformSettings


def test_polling_fails_instead_of_reporting_success_on_timeout() -> None:
    check = Mock(side_effect=AssertionError("snapshot missing"))
    with pytest.raises(TimeoutError, match="snapshot missing"):
        wait_for(check, "silver", timeout=0)


def test_connector_requires_a_running_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "common.runtime_checks.get_json",
        lambda _: {
            "connector": {"state": "RUNNING"},
            "tasks": [{"state": "FAILED"}],
        },
    )
    with pytest.raises(AssertionError):
        check_connector(PlatformSettings(_env_file=None))


def test_flink_requires_a_completed_checkpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    def response(url: str) -> dict:
        if url.endswith("/jobs/overview"):
            return {
                "jobs": [{"name": "openlake-commerce-streaming", "state": "RUNNING", "jid": "job"}]
            }
        return {"counts": {"completed": 0}}

    monkeypatch.setattr("common.runtime_checks.get_json", response)
    with pytest.raises(AssertionError):
        check_flink("http://flink")
