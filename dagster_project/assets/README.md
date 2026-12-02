# Dagster Assets

The asset graph in `dagster_project/definitions.py` verifies the source and live silver ingestion before building/testing dbt and running the Great Expectations 1.x checkpoint. Provision the cluster first with `python scripts/pipeline.py bootstrap`.
