# Superset dashboards

After core bootstrap, run `python scripts/pipeline.py addons`. Superset 4.1.1
uses a pinned Trino driver and persistent metadata volume. Startup migrates its
metadata database, creates an administrator if missing, and provisions eight
datasets, fifteen charts, and seven dashboards from `dashboards/commerce.json`.

Open http://localhost:8088 with `admin` / `admin`. Configure
`SUPERSET_ADMIN_USER`, `SUPERSET_ADMIN_PASSWORD`, and `SUPERSET_SECRET_KEY` before
first initialization. Existing passwords are preserved.

Dashboards cover revenue, realtime orders, payments, campaigns, customer 360,
inventory, and quality. Charts query live Trino data. Quality reads the latest
complete checkpoint from `iceberg.gold.mart_data_quality`, including failed
expectations. All quality rows for a run are inserted together.

Run `python scripts/pipeline.py bi-check` to force all fifteen chart queries,
export `dashboards/openlake_commerce_dashboard.zip`, import it through the native
API, and verify stable identities and working queries. The checked-in ZIP is a
native export, also importable through the Dashboards UI. Its connection uses
Docker hostname `trino`; adjust it for another deployment.

The JSON specification and bootstrap script are the editable source of truth.
Managed UI edits are overwritten at bootstrap. SQLite metadata and the local
Gunicorn setup are intended for development.
