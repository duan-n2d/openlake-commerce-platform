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

Superset provisions seven dashboards with fifteen charts over live Trino data. DataHub publishes live source/Kafka/warehouse schemas, dbt dependencies, and dashboard relationships. OpenLineage records actual batch outcomes and observed streaming runs, with a durable local journal and optional DataHub delivery. This is a local development project, not a production deployment.

## Run the pipeline

Requirements: Docker Engine/Desktop with Compose, Python 3.11+, and disk space for the images/build cache. The core stack completed a local bootstrap with 7.7 GiB RAM on December 11, 2026; this is one observed run, not a guaranteed minimum. Allow at least 16 GB for the complete stack with Superset, DataHub, and OpenLineage. The first build downloads Python dependencies and compiles MinIO from its pinned source release.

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

## Release Guard local slice

Release Guard serves one approved net revenue value for a UTC day and currency. A separate synthetic refund source follows Postgres → Debezium → Kafka → a dedicated Flink job → Iceberg. The validator compares the same ten fixture business keys against a frozen Postgres reference and pinned order/refund Iceberg snapshots. Only a passing candidate becomes an immutable Postgres release; the read API, HTML card and local MCP tool use the current release pointer. Rollback selects an earlier published release without changing its original `as_of`.

The fixture is USD on 2026-12-11: five settled orders total 400.00, four completed refunds total 50.00, and one pending refund is 10.00. Formula v1 includes the pending refund and yields 340.00; v2 excludes it and yields 350.00. A candidate missing F1 would yield 370.00 and must be rejected. Amounts are checked in integer minor units.

From a shell with Docker access and a free set of local stack ports, run the one-command synthetic demo against a **new** project name:

```bash
python3 scripts/release_guard_demo.py --project openlake_rg_demo_example --report docs/release-guard/evidence/demo-example.json
```

The command refuses a project with existing containers **or volumes**, runs core bootstrap without add-ons, applies migrations, seeds only the ten fixture rows, probes pinned snapshots, rejects the missing-refund candidate, replays the ten rows twice, publishes v2, rolls back to v1, compares a real MCP stdio call with the API, and runs the original runtime smoke. The probe artifact contains the frozen ten-row Postgres reference and hashes binding it to its source snapshot and `as_of`; publish fails if that artifact is changed or the source fixture rows have changed since the probe. The demo verifies both manifest provenance strings. It does not remove containers or volumes. See [the runbook](docs/release-guard/RUNBOOK.md) and [the execution tracker](docs/release-guard/OPENLAKE_RELEASE_GUARD_TRACKER.md) for exact results and limits. The live card is at `http://localhost:8000/analytics/release-guard/card`.

For a second fresh project after images have already been built locally, add `--skip-build`; the project name must still be new. The hardened core-only run on December 11, 2026 passed 21 subprocess steps, six API/manifest checks and the original runtime smoke after a dbt refresh following synthetic source writes. Its report is `docs/release-guard/evidence/demo-hardened-20261211.json`. The measured durations were 10.636 s for rejection detection, 52.071 s for two replays through publish, and 6.105 s for rollback through API serving; these are observations, not SLAs. A separate volume-only regression returned nonzero before bootstrap, and a source-drift regression returned publish exit 1 without changing the pointer, then restored synthetic F1.

The pinned proof covers the fixture keys at a quiet local source. It is not a global multi-table snapshot or a production availability guarantee. The local stack has no HA, and the demo does not provide a production freshness SLA or exactly-once guarantee.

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

Core pipeline verified locally on December 2, 2026: 24 dbt models and 37 data tests on Trino; nine source freshness checks; GX validation of all three critical datasets; CDC create/update/refund/delete probes; API/source revenue reconciliation; and a complete bootstrap rerun that reused one active writer. Tests ran against Docker Engine in Ubuntu/WSL.

Add-ons verified on December 3, 2026: 24 Python tests; both Dagster modes; fifteen real chart queries with native ZIP export/reimport; sixty cataloged datasets, seven dashboards, and fifteen charts; stored source-to-dashboard relationships; searchable OpenLineage jobs; journal replay; and DataHub frontend availability. The add-on bootstrap fails on transport, query, metadata, or verification errors.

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

To add Superset, DataHub, and OpenLineage after a successful bootstrap:

```bash
python scripts/pipeline.py addons
# Or provision everything from the beginning:
python scripts/pipeline.py bootstrap --with-addons --generate-orders 3
```

Allow at least 16 GB RAM for the complete stack. DataHub uses a separate persistent metadata Kafka broker, MySQL, Elasticsearch, and schema registry. Initialization jobs run before GMS and the frontend. The command verifies actual chart queries, exports/imports a native Superset ZIP, publishes metadata, replays the lineage journal, and checks stored relationships and search results. Rerun with `addons --skip-build` to reuse images and stable asset identities.

Superset is at http://localhost:8088 (`admin` / `admin`); DataHub is at http://localhost:9002 (`datahub` / `datahub`). These are local development defaults. Configure Superset credentials and secrets before first initialization; its bootstrap does not reset existing passwords. See [Superset](superset/README.md), [metadata publishing](infra/datahub/recipes/README.md), and [OpenLineage](openlineage/README.md) for details.

For Dagster to also verify BI and publish metadata, start it with the full overlay and `quality` profile. The overlay enables the two additional assets. The core-only Dagster job retains four assets and can run independently of the add-ons.

The manual integration workflow has an `include_addons` option and a runner label input. Choose a runner with at least 16 GB RAM for the full test; its default hosted runner only runs the core pipeline.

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
