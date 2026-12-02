"""Render Flink CDC DDL from the checked-in Postgres source schema."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TYPES = {
    "UUID": "STRING",
    "TEXT": "STRING",
    "BOOLEAN": "BOOLEAN",
    "INTEGER": "INT",
    "TIMESTAMPTZ": "TIMESTAMP_LTZ(3)",
    "DATE": "DATE",
}


def source_tables() -> dict[str, list[tuple[str, str]]]:
    schema = (ROOT / "infra/postgres/init.sql").read_text(encoding="utf-8")
    tables = {}
    for name, body in re.findall(
        r"CREATE TABLE IF NOT EXISTS commerce\.(\w+) \((.*?)\n\);", schema, re.S
    ):
        columns = re.findall(
            r"^    (\w+) (UUID|TEXT|BOOLEAN|TIMESTAMPTZ|DATE|INTEGER|NUMERIC\(\d+,\s*\d+\))",
            body,
            re.M,
        )
        tables[name] = [
            (col, TYPES.get(kind, kind.replace("NUMERIC", "DECIMAL"))) for col, kind in columns
        ]
    if len(tables) != 10 or any(not columns for columns in tables.values()):
        raise ValueError("Expected ten nonempty source table contracts")
    return tables


def render() -> str:
    statements = ["USE silver"]
    for name, columns in source_tables().items():
        key = columns[0][0]
        source_columns = [
            f"    {col} {'BIGINT' if kind == 'DATE' else kind}" for col, kind in columns
        ]
        source_columns += [
            "    record_updated_at TIMESTAMP_LTZ(3) METADATA FROM 'value.ingestion-timestamp' VIRTUAL",
            f"    PRIMARY KEY ({key}) NOT ENFORCED",
        ]
        statements.append(
            f"CREATE TEMPORARY TABLE kafka_{name} (\n" + ",\n".join(source_columns) + "\n) WITH (\n"
            "    'connector' = 'kafka',\n"
            f"    'topic' = 'openlake_pg.public.{name}',\n"
            "    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',\n"
            f"    'properties.group.id' = 'openlake-silver-{name}',\n"
            "    'scan.startup.mode' = 'earliest-offset',\n"
            "    'format' = 'debezium-json',\n"
            "    'debezium-json.timestamp-format.standard' = 'ISO-8601'\n)"
        )
        target_columns = [f"    {col} {kind}" for col, kind in columns]
        target_columns += [
            "    record_updated_at TIMESTAMP_LTZ(3)",
            f"    PRIMARY KEY ({key}) NOT ENFORCED",
        ]
        statements.append(
            f"CREATE TABLE IF NOT EXISTS silver.{name} (\n"
            + ",\n".join(target_columns)
            + "\n) WITH ('format-version' = '2', 'write.upsert.enabled' = 'true')"
        )
        fields = [
            f"CAST(TIMESTAMPADD(DAY, CAST({col} AS INT), DATE '1970-01-01') AS DATE) AS {col}"
            if kind == "DATE"
            else col
            for col, kind in columns
        ] + ["record_updated_at"]
        statements.append(
            f"INSERT INTO silver.{name}\nSELECT " + ", ".join(fields) + f"\nFROM kafka_{name}"
        )

    pattern = "openlake_pg[.]public[.](" + "|".join(source_tables()) + ")"
    statements += [
        "CREATE TEMPORARY TABLE kafka_raw (\n"
        "    payload STRING,\n"
        "    topic STRING METADATA VIRTUAL,\n"
        "    kafka_partition INT METADATA FROM 'partition' VIRTUAL,\n"
        "    kafka_offset BIGINT METADATA FROM 'offset' VIRTUAL,\n"
        "    ingest_ts TIMESTAMP_LTZ(3) METADATA FROM 'timestamp' VIRTUAL\n"
        ") WITH (\n    'connector' = 'kafka',\n"
        f"    'topic-pattern' = '{pattern}',\n"
        "    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',\n"
        "    'properties.group.id' = 'openlake-bronze',\n"
        "    'scan.startup.mode' = 'earliest-offset',\n    'format' = 'raw'\n)",
        "CREATE TABLE IF NOT EXISTS bronze.raw_cdc_events (\n"
        "    event_id STRING, source_table STRING, op STRING, payload STRING,\n"
        "    event_ts TIMESTAMP_LTZ(3), ingest_ts TIMESTAMP_LTZ(3),\n"
        "    PRIMARY KEY (event_id) NOT ENFORCED\n"
        ") WITH ('format-version' = '2', 'write.upsert.enabled' = 'true')",
        "INSERT INTO bronze.raw_cdc_events\n"
        "SELECT CONCAT(topic, ':', CAST(kafka_partition AS STRING), ':', CAST(kafka_offset AS STRING)),\n"
        "    REGEXP_EXTRACT(topic, 'openlake_pg[.]public[.](.*)', 1),\n"
        "    JSON_VALUE(payload, '$.op'), payload,\n"
        "    TO_TIMESTAMP_LTZ(CAST(JSON_VALUE(payload, '$.source.ts_ms') AS BIGINT), 3), ingest_ts\n"
        "FROM kafka_raw WHERE payload IS NOT NULL",
    ]
    return ";\n\n".join(statements) + ";\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / "flink_jobs/sql/bronze_cdc_tables.sql"
    expected = render()
    if args.check:
        if target.read_text(encoding="utf-8") != expected:
            raise SystemExit("Flink DDL is stale; run python scripts/render_ingestion.py")
        print("All ten CDC table contracts are synchronized.")
    else:
        target.write_text(expected, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
