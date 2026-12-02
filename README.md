# OpenLake Commerce Platform

A local ecommerce data platform: Postgres → Debezium → Kafka → Flink → Iceberg on MinIO/Polaris → Trino → dbt → FastAPI. Great Expectations validates the persisted data; Dagster can refresh marts after ingestion is running.

## What is implemented

- Ten operational tables, realistic order/payment/clickstream generation, and a pre-provisioned logical replication publication.
- Bronze CDC envelopes with stable topic/partition/offset identifiers, plus current-state silver tables for all ten sources. Iceberg v2 primary keys and upserts handle updates, deletes, and replay.
- One Flink statement-set job writes all sinks with coordinated checkpoints. Realtime order metrics aggregate payments per order before joining, avoiding revenue multiplication. Campaign conversion counts purchasing sessions.
- dbt staging, facts, dimensions, and marts in explicit `silver`/`gold` schemas, with a checked-in environment-aware profile, tests, and source freshness checks.
- FastAPI with a shared, synchronized TTL cache and explicit Trino resource cleanup. Customer 360 aggregates orders separately from clickstream activity.
- Great Expectations 1.x table assets, suites, validation definitions, and a Python Checkpoint. Invalid or empty critical datasets fail the command and produce a JSON report.
- An end-to-end bootstrap command, runtime checks, disposable CDC mutation probes, and a manually runnable GitHub integration workflow.
- A persistent Postgres-backed Polaris metastore and a MinIO image built from pinned community source. The old public MinIO images and binary archives are no longer available.

Superset dashboard definitions and DataHub recipes remain optional scaffolding. The supplied dashboard YAML is a design document, not an importable Superset export. OpenLineage transport and DataHub ingestion are not part of the verified pipeline. This is a local development project, not a production deployment.

## Run the pipeline

Requirements: Docker Engine/Desktop with Compose, Python 3.11+, roughly 16 GB available RAM, and disk space for the images/build cache. The first build downloads Python dependencies and compiles MinIO from its pinned source release.

From the repository root:

```bash
python scripts/pipeline.py bootstrap --generate-orders 3
```

No host Python packages or `.env` file are required. Containers receive internal service addresses through Compose. To customize credentials or images, copy `.env.example` to `.env` before the first run. The application database user and Debezium replication credentials in `infra/postgres/init.sql` are local defaults; changing those identities also requires updating the initialization SQL before creating the database volume.

On a Windows machine where Docker is installed inside Ubuntu/WSL, run from that Ubuntu shell:

```bash
cd /mnt/c/Users/dnguye22/duan/openlake-commerce-platform
python3 scripts/pipeline.py bootstrap --generate-orders 3
```

Bootstrap starts core, lakehouse, and streaming services; creates Kafka topics; registers Debezium; optionally generates orders; submits or reuses the Flink job; waits for snapshots; probes CDC insert/update/delete; builds and tests dbt; runs quality checks; and verifies API revenue against the source database. It stops on the first failed command. Diagnostic errors remain visible.

Run again without adding more orders or rebuilding images:

```bash
python scripts/pipeline.py bootstrap --skip-build
```

This reuses a running writer. If Flink has failed, inspect its logs before resubmitting. Keep the Kafka log and catalog volumes together: restarting a job without a savepoint reconstructs current state by replaying retained Kafka records. The local configuration retains topics for seven days; recovery after those records expire requires a new source snapshot. Checkpoints are stored in a shared local volume; this is not an HA cluster.

## Individual operations

```bash
python scripts/pipeline.py topics
python scripts/pipeline.py register-connector
python scripts/pipeline.py flink-job
python scripts/pipeline.py dbt-build
python scripts/pipeline.py quality
python scripts/pipeline.py smoke
docker compose run --rm --no-deps runner python -m data_generator.cli generate --events 10
```

`make pipeline` and `./scripts/dev.ps1 pipeline` are equivalent entry points when Docker is available in that shell. `make smoke` performs static checks; `make smoke-runtime` performs live checks. Stop a stack while preserving its data:

```bash
docker compose --profile '*' down
```

`make clean` also deletes the project's volumes. Do not use it to perform an ordinary restart.

## Service URLs

| Service | URL |
| --- | --- |
| API and OpenAPI | http://localhost:8000/docs |
| Debezium Connect | http://localhost:8083 |
| Kafka host listener | localhost:29092 |
| Flink | http://localhost:8081 |
| MinIO console | http://localhost:9001 |
| Polaris catalog | http://localhost:8181/api/catalog |
| Polaris health | http://localhost:8182/q/health |
| Trino | http://localhost:8080 |
| Dagster, when started | http://localhost:3000 |

The `/health` endpoint checks that the API process is alive; runtime smoke checks exercise the analytics endpoints and their data dependencies. Never expose the local credentials/services directly to the public internet.

## Validation

```bash
python -m venv .venv
# Activate .venv using your shell, then:
python -m pip install -e '.[dev,quality]'
python -m pytest
python -m ruff check .
python scripts/render_ingestion.py --check
python scripts/smoke_test.py --static
docker compose --profile core --profile streaming --profile lakehouse config -q
docker compose -f docker-compose.yml -f docker-compose.full.yml --profile full config -q
```

The SQL regression tests use SQLite fixtures to catch aggregation bugs. Quality tests execute real GX Checkpoints against SQLite, including negative, duplicate, invalid-status, and empty inputs. Neither replaces the full pipeline test.

Verified locally on December 2, 2026: 19 Python tests; 24 dbt models and 37 data tests on Trino; nine source freshness checks; GX validation of all three critical datasets; CDC create/update/refund/delete probes; API/source revenue reconciliation; Dagster definition loading; and a complete bootstrap rerun that reused one active writer. Tests ran against Docker Engine in Ubuntu/WSL. BI and metadata add-ons were not included in this validation.

The live bootstrap verifies all ten source/silver row counts and unique IDs, Debezium task states, one running Flink job with completed checkpoints, bronze ingestion, CDC insert/update/delete, dbt tests/freshness, quality results, and API revenue reconciliation. Stop any continuously running generator before using the snapshot/revenue checks: they compare independently committed snapshots and expect a quiet source.

In GitHub Actions, `ci` runs unit/quality tests, lint, contract drift checks, and Compose validation. Run **Full pipeline integration** manually in Actions to build and test the entire stack twice, capturing Compose logs, dbt artifacts, and the GX report. Source freshness warns after 24 hours without a CDC event. Idle local reference tables have no hard freshness deadline; liveness is verified separately through task health, checkpoints, and mutation probes. Set explicit `error_after` thresholds when adopting a continuous workload and a business freshness SLA.

When changing the Postgres source schema, regenerate the reviewable Flink DDL:

```bash
python scripts/render_ingestion.py
```

Flink owns Iceberg table creation so identifier fields and upsert properties stay consistent. Do not pre-create legacy versions of the tables with the old Trino SQL. `scripts/create_iceberg_tables.sql` now creates namespaces only. An existing pre-upgrade local stack requires a deliberate migration or a fresh development stack; the bootstrap does not delete existing data.

## Dagster and optional services

After bootstrap:

```bash
docker compose --profile quality up -d --build dagster
```

Its asset job verifies ingestion before building/testing dbt and running GX. The hourly schedule is defined but stopped by default; enable it in Dagster only when wanted. Cluster provisioning and Flink submission are handled by bootstrap, so the Dagster container does not need a Docker socket or CLI.

Superset (`bi`) and DataHub (`catalog` in `docker-compose.full.yml`) are separate, unfinished integrations. They are not prerequisites for the working pipeline command. See the corresponding READMEs/recipes for current limitations.

## Troubleshooting

- Inspect `docker compose logs --tail=100 <service>` and the Flink job's exception/checkpoint tabs.
- A connector with zero tasks or any failed task is a smoke-test failure. Confirm the pre-created publication and `REPLICA IDENTITY FULL` on source tables.
- Containers use `kafka:9092`; host tools use `localhost:29092`.
- Polaris API health is on port **8182**. Catalog creation requires an OAuth token and the correct `Polaris-Realm` header.
- For JSONB writes, use the packaged writer, which adapts event properties with Psycopg `Jsonb`.
- A failed dbt freshness check can indicate an idle source rather than a stopped connector; inspect event times and task health before resetting anything.

## Architecture

```mermaid
flowchart LR
    PG[Postgres] --> DZ[Debezium]
    DZ --> K[Kafka]
    K --> F[Flink statement set]
    F --> B[Bronze CDC]
    F --> S[Silver current state]
    F --> R[Realtime gold]
    M[MinIO + Polaris] --- B
    M --- S
    M --- R
    S --> T[Trino + dbt]
    T --> G[Gold marts]
    G --> API[FastAPI]
    R --> API
    D[Dagster] -. refreshes .-> T
    G --> Q[Great Expectations]
```

MIT license. Future work includes importable dashboards, metadata/lineage transport, bounded streaming state, retention-aware recovery, compaction, monitoring, and deployment hardening.
