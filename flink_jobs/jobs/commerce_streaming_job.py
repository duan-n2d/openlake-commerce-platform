from __future__ import annotations

import os
from pathlib import Path
from string import Template

from pyflink.table import EnvironmentSettings, TableEnvironment

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def _statement_sets(script_name: str) -> list[str]:
    text = (SQL_DIR / script_name).read_text(encoding="utf-8")
    defaults = {
        "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
        "POLARIS_URI": "http://polaris:8181/api/catalog",
        "POLARIS_CLIENT_ID": "root",
        "POLARIS_CLIENT_SECRET": "s3cr3t",
        "POLARIS_REALM": "POLARIS",
        "MINIO_ENDPOINT": "http://minio:9000",
        "MINIO_ROOT_USER": "minioadmin",
        "MINIO_ROOT_PASSWORD": "minioadmin",
    }
    # Escape SQL literals; only named configuration placeholders are substituted.
    text = Template(text).safe_substitute(
        {key: os.getenv(key, value).replace("'", "''") for key, value in defaults.items()}
    )
    return [statement.strip() for statement in text.split(";") if statement.strip()]


def main() -> None:
    settings = EnvironmentSettings.in_streaming_mode()
    table_env = TableEnvironment.create(settings)
    table_env.get_config().set("pipeline.name", "openlake-commerce-streaming")
    table_env.get_config().set("table.local-time-zone", "UTC")
    table_env.get_config().set("execution.checkpointing.interval", "10 s")
    table_env.get_config().set("execution.checkpointing.mode", "EXACTLY_ONCE")
    table_env.get_config().set("execution.checkpointing.storage", "filesystem")
    table_env.get_config().set("execution.checkpointing.dir", "file:///opt/flink/checkpoints")
    table_env.get_config().set("table.exec.source.cdc-events-duplicate", "true")

    table_env.get_config().get_configuration().set_string(
        "kafka.bootstrap.servers", os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    )

    inserts = table_env.create_statement_set()
    for script in ("catalog.sql", "bronze_cdc_tables.sql", "realtime_metrics.sql"):
        for statement in _statement_sets(script):
            # All sinks share one job and one coordinated checkpoint.
            if statement.lstrip().upper().startswith("INSERT INTO"):
                inserts.add_insert_sql(statement)
            else:
                table_env.execute_sql(statement)
    result = inserts.execute()
    print(f"Submitted Flink job: {result.get_job_client().get_job_id()}", flush=True)


if __name__ == "__main__":
    main()
