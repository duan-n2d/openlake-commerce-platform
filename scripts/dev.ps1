param(
    [Parameter(Position = 0)]
    [ValidateSet("pipeline", "up", "down", "restart", "logs", "seed", "generate", "topics", "register-connector", "flink-job", "dbt-run", "dbt-test", "ge-check", "dagster", "superset", "addons", "metadata", "bi-check", "api", "smoke", "smoke-runtime", "compose-config", "clean")]
    [string]$Command = "up"
)

$ErrorActionPreference = "Stop"

switch ($Command) {
    "pipeline" { python scripts/pipeline.py bootstrap }
    "up" { docker compose --profile core --profile lakehouse up -d --build }
    "down" { docker compose --profile '*' down }
    "restart" {
        docker compose --profile '*' down
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        python scripts/pipeline.py bootstrap --skip-build
    }
    "logs" { docker compose logs -f --tail=200 }
    "seed" { docker compose run --rm --no-deps runner python scripts/init_postgres.py }
    "generate" { docker compose run --rm --no-deps runner python -m data_generator.cli generate --continuous }
    "topics" { python scripts/pipeline.py topics }
    "register-connector" { python scripts/pipeline.py register-connector }
    "flink-job" { python scripts/pipeline.py flink-job }
    "dbt-run" { python scripts/pipeline.py dbt-build }
    "dbt-test" { docker compose run --rm --no-deps runner dbt test --project-dir dbt --profiles-dir dbt }
    "ge-check" { python scripts/pipeline.py quality }
    "dagster" { docker compose --profile quality up -d dagster }
    "superset" { docker compose --profile bi up -d superset }
    "addons" { python scripts/pipeline.py addons }
    "metadata" { python scripts/pipeline.py metadata }
    "bi-check" { python scripts/pipeline.py bi-check }
    "api" { uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload }
    "smoke" { python scripts/smoke_test.py --static }
    "smoke-runtime" { python scripts/pipeline.py smoke }
    "compose-config" { docker compose config }
    "clean" { docker compose down -v --remove-orphans }
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
