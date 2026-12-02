from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

from psycopg.adapt import Transformer
from psycopg.types.json import Jsonb

from common.settings import PlatformSettings
from data_generator.db import CommerceWriter
from data_generator.generator import SyntheticCommerceGenerator


def test_clickstream_properties_are_adapted_without_mutating_generated_events() -> None:
    generator = SyntheticCommerceGenerator(seed=7)
    generated = generator.order(uuid4(), [generator.product()])
    conn = MagicMock()
    writer = CommerceWriter(PlatformSettings(_env_file=None))
    writer._insert_generated_order(conn, generated)
    cur = conn.cursor.return_value.__enter__.return_value
    clickstream_calls = [
        call for call in cur.executemany.call_args_list if "clickstream_events" in call.args[0]
    ]
    assert len(clickstream_calls) == 1
    for persisted, original in zip(clickstream_calls[0].args[1], generated.clickstream_events, strict=True):
        assert isinstance(persisted["event_properties"], Jsonb)
        assert isinstance(original["event_properties"], dict)
        assert persisted["event_properties"].obj == original["event_properties"]
        # Exercise Psycopg's real adaptation machinery without a live Postgres server.
        assert Transformer().as_literal(persisted["event_properties"]).endswith(b"::jsonb")
