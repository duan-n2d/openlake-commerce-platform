"""Separate CDC sink for the bounded synthetic Release Guard refund source."""

from __future__ import annotations

import os

from commerce_streaming_job import _statement_sets
from pyflink.table import EnvironmentSettings, TableEnvironment


def main() -> None:
    table_env = TableEnvironment.create(EnvironmentSettings.in_streaming_mode())
    table_env.get_config().set("pipeline.name", "openlake-release-guard-refunds")
    table_env.get_config().set("table.local-time-zone", "UTC")
    table_env.get_config().set("execution.checkpointing.interval", "10 s")
    table_env.get_config().set("execution.checkpointing.mode", "EXACTLY_ONCE")
    table_env.get_config().set("execution.checkpointing.storage", "filesystem")
    table_env.get_config().set("execution.checkpointing.dir", "file:///opt/flink/checkpoints")
    table_env.get_config().get_configuration().set_string(
        "kafka.bootstrap.servers", os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    )
    inserts = table_env.create_statement_set()
    for script in ("catalog.sql", "release_guard_refunds.sql"):
        for statement in _statement_sets(script):
            if statement.lstrip().upper().startswith("INSERT INTO"):
                inserts.add_insert_sql(statement)
            else:
                table_env.execute_sql(statement)
    result = inserts.execute()
    print(f"Submitted Release Guard refund job: {result.get_job_client().get_job_id()}", flush=True)


if __name__ == "__main__":
    main()
