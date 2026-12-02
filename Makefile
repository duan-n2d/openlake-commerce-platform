SHELL := /bin/bash
COMPOSE := docker compose
PROJECT := openlake-commerce-platform

.PHONY: pipeline up down restart logs seed generate flink-job dbt-run dbt-test ge-check dagster superset clean smoke smoke-runtime compose-config topics register-connector api

pipeline:
	python scripts/pipeline.py bootstrap

up:
	$(COMPOSE) --profile core --profile lakehouse up -d --build

down:
	$(COMPOSE) --profile '*' down

restart:
	$(COMPOSE) --profile '*' down
	python scripts/pipeline.py bootstrap --skip-build

logs:
	$(COMPOSE) logs -f --tail=200

seed:
	$(COMPOSE) run --rm --no-deps runner python scripts/init_postgres.py

generate:
	$(COMPOSE) run --rm --no-deps runner python -m data_generator.cli generate --continuous

topics:
	python scripts/pipeline.py topics

register-connector:
	python scripts/pipeline.py register-connector

flink-job:
	python scripts/pipeline.py flink-job

dbt-run:
	python scripts/pipeline.py dbt-build

dbt-test:
	$(COMPOSE) run --rm --no-deps runner dbt test --project-dir dbt --profiles-dir dbt

ge-check:
	python scripts/pipeline.py quality

dagster:
	$(COMPOSE) --profile quality up -d dagster

superset:
	$(COMPOSE) --profile bi up -d superset

addons:
	python scripts/pipeline.py addons

metadata:
	python scripts/pipeline.py metadata

bi-check:
	python scripts/pipeline.py bi-check

api:
	uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload

compose-config:
	$(COMPOSE) config

smoke:
	python scripts/smoke_test.py --static

smoke-runtime:
	python scripts/pipeline.py smoke

clean:
	$(COMPOSE) down -v --remove-orphans
