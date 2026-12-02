# OpenLineage

`common.lineage` uses the official Python SDK. It records START/COMPLETE/FAIL for
real batch executions and RUNNING observations for branches of the actual Flink
job. Streaming observations do not claim completion; skipped dbt models do not
emit success.

Events are appended under a file lock to `logs/openlineage/events.jsonl` before
optional HTTP delivery. Core runs record locally. The full overlay configures
DataHub 1.0.0's native endpoint:
`http://datahub-gms:8080/openapi/openlineage/api/v1/lineage`.
Add-on commands use strict delivery. API reads use best-effort delivery with a
short timeout to preserve query availability.

The producer URI identifies the Python SDK, as required by the pinned receiver's
orchestrator mapping. Jobs use namespace `openlake-commerce-local`. Warehouse
datasets use `trino://trino:8080` and `iceberg.<schema>.<table>`, matching
metadata publisher URNs. Kafka uses `kafka://kafka:9092`. Events contain no customer
records or SQL query text.

The add-on command replays the local journal after provisioning DataHub, including
core runs recorded earlier. Replay preserves run IDs and does not append copies
locally. Repeated delivery updates the same run. Use the full runner command
`python -m common.lineage replay` to retry explicitly. The client supports
`DATAHUB_TOKEN` for authenticated receivers. Journals are not automatically rotated.

The dbt wrapper reads execution times, aliases, source identifiers, and
dependencies from actual artifacts. Quality, BI verification, and uncached API
reads also record actual outcomes. The Flink observer reports table-level
dependencies from the configured statement set; it is not a connector plugin or
column-level lineage collector.
