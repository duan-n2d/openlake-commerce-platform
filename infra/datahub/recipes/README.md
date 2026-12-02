# DataHub metadata publishing

Run `python scripts/pipeline.py addons` after core bootstrap. Refresh only metadata
on a running full stack with `python scripts/pipeline.py metadata`.
The supported publisher is `scripts/publish_metadata.py`, using DataHub 1.0.0 REST
metadata change proposals. It replaces the old untested recipes and requires no
separate ingestion CLI.

The publisher reads live PostgreSQL/Trino column metadata, actual dbt
`target/manifest.json`, and managed Superset assets returned by its API. It
publishes source/Kafka/warehouse schemas, source-to-Kafka-to-silver relationships,
Flink sink dependencies, dbt dependencies, and chart/dashboard relationships.
Sources use `commerce.commerce.<table>`; the historical Kafka topic contract
remains `openlake_pg.public.<table>`. Kafka schemas describe the Debezium envelope.

Dataset URNs use platform trino, postgres, or kafka and fabric PROD to match the
pinned OpenLineage receiver's default. PROD is an identifier here, not a claim
that this local stack is production. UUIDs remain stable across upserts/imports.
Publishing does not delete unrelated metadata. Counts are saved to
`logs/metadata/publish.json`.

The full overlay initializes persistent storage before starting GMS.
UI: http://localhost:9002 (`datahub` / `datahub`).
GMS: http://localhost:8085. Authentication is disabled locally; the client supports
`DATAHUB_TOKEN` for an authenticated server.

`scripts/check_observability.py` verifies stored schemas/relationships, search
results, OpenLineage jobs, BI asset counts, and frontend availability.
Column-level transformations and removal of obsolete assets are not implemented.
