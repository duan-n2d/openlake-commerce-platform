# Dagster Jobs

`openlake_commerce_full_refresh` verifies existing ingestion, refreshes dbt marts, and validates quality. It does not start containers, submit a new Flink writer, or emit OpenLineage events. Cluster lifecycle belongs to `scripts/pipeline.py`.
