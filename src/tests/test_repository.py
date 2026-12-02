from __future__ import annotations

from unittest.mock import Mock

import pytest

from api.main import get_repository
from api.repository import AnalyticsRepository
from common.settings import PlatformSettings


def test_repository_is_reused_across_requests() -> None:
    get_repository.cache_clear()
    try:
        assert get_repository() is get_repository()
    finally:
        get_repository.cache_clear()


@pytest.mark.parametrize("fails", [False, True])
def test_query_closes_resources_and_caches_only_successes(fails: bool) -> None:
    repo = AnalyticsRepository(PlatformSettings(_env_file=None))
    conn = Mock()
    cur = conn.cursor.return_value
    cur.description = [("order_count",)]
    cur.fetchall.return_value = [(3,)]
    repo._connection = Mock(return_value=conn)
    if fails:
        cur.execute.side_effect = RuntimeError("query failed")
        for _ in range(2):
            with pytest.raises(RuntimeError, match="query failed"):
                repo.query("SELECT order_count")
        assert cur.execute.call_count == 2
    else:
        assert repo.query("SELECT order_count") == [{"order_count": 3}]
        assert repo.query("SELECT order_count") == [{"order_count": 3}]
        cur.execute.assert_called_once()
    assert conn.close.call_count == (2 if fails else 1)
    assert cur.close.call_count == (2 if fails else 1)
