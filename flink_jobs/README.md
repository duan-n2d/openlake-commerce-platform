# Flink CDC and realtime jobs

Run `python scripts/pipeline.py bootstrap` from the repository root to provision dependencies and submit the job. `python scripts/pipeline.py flink-job` reuses an existing active writer.

`infra/flink/Dockerfile` installs Python/PyFlink 1.20.0 and pins the Kafka SQL 3.3.0-1.20, Iceberg runtime 1.8.1 for Flink 1.20, Iceberg AWS 1.8.1, and Hadoop client 3.3.6 bundles on the runtime classpath. No manually downloaded plugin directory is needed.

`scripts/render_ingestion.py` derives the source column contracts from `infra/postgres/init.sql`. The generated `sql/bronze_cdc_tables.sql` handles all ten source tables. It uses ISO-8601 parsing for Postgres TIMESTAMPTZ values and converts Debezium's integer DATE values from epoch days. Every silver table has `record_updated_at` metadata and an Iceberg identifier key.

`jobs/commerce_streaming_job.py` executes DDL before submitting all inserts in one statement set. Checkpoints run every ten seconds. Iceberg commits on checkpoints, so a running job without completed checkpoints is not ready. The source primary keys plus CDC duplicate normalization and Iceberg v2 upserts preserve current state across insert/update/delete and replay. Bronze IDs derive from Kafka topic, partition, and offset; payloads are stored as strings because Iceberg does not support a native JSON column.

Realtime tables are mutable keyed aggregates, not append-only snapshots of an unbounded join. Payments aggregate per order before joining orders; minute groups use order/event timestamps and accept later CDC corrections. Inventory alerts disappear when stock recovers. Session and aggregate state grows with history; this local demo does not configure a state TTL that would silently truncate historical totals.

The shared checkpoint volume supports task recovery within the local cluster. JobManager HA and automatic savepoint restore are not configured. Fresh submission replays retained Kafka history; retention expiry requires a new snapshot. Keep one writer per table and preserve the catalog/Kafka volumes together.
