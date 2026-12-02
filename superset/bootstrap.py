"""Create managed BI assets with stable UUIDs inside the pinned Superset image."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from superset.app import create_app

ROOT = Path(__file__).resolve().parent
SPEC = json.loads((ROOT / "dashboards/commerce.json").read_text(encoding="utf-8"))


def asset_uuid(kind: str, key: str):
    return uuid5(
        NAMESPACE_URL, f"https://github.com/duan-n2d/openlake-commerce-platform/{kind}/{key}"
    )


def chart_config(spec: dict, dataset_id: int, time_column: str | None) -> tuple[dict, dict]:
    metrics = [
        {
            "expressionType": "SQL",
            "sqlExpression": sql,
            "label": label,
            "hasCustomLabel": True,
            "optionName": f"metric_{i}",
        }
        for i, (label, sql) in enumerate(spec.get("metrics", {}).items())
    ]
    form = {
        "datasource": f"{dataset_id}__table",
        "time_range": "No filter",
        "row_limit": 1000,
        "adhoc_filters": [],
        "color_scheme": "supersetColors",
        "y_axis_format": spec.get("format", ",.2f"),
        "number_format": spec.get("format", ",.2f"),
    }
    query = {
        "columns": [],
        "metrics": metrics,
        "row_limit": 1000,
        "time_range": "No filter",
        "filters": [],
        "extras": {},
    }
    if spec["type"] == "table":
        form.update(
            viz_type="table",
            query_mode="raw",
            all_columns=spec["columns"],
            page_length=25,
            include_search=True,
            table_timestamp_format="smart_date",
        )
        query["columns"] = spec["columns"]
    elif spec["type"] == "number":
        form.update(viz_type="big_number_total", metric=metrics[0], subheader="")
    else:
        form.update(
            viz_type="echarts_timeseries_line",
            granularity_sqla=time_column,
            time_grain_sqla=spec.get("grain", "P1D"),
            metrics=metrics,
            groupby=[],
            show_legend=True,
            rich_tooltip=True,
            zoomable=True,
            x_axis_time_format="smart_date",
            truncateYAxis=False,
        )
        query.update(
            granularity=time_column,
            is_timeseries=True,
            extras={"time_grain_sqla": spec.get("grain", "P1D")},
        )
    return form, {
        "datasource": {"id": dataset_id, "type": "table"},
        "force": False,
        "queries": [query],
        "form_data": form,
        "result_format": "json",
        "result_type": "full",
    }


def main() -> None:
    app = create_app()
    with app.app_context():
        from superset.connectors.sqla.models import SqlaTable
        from superset.models.core import Database
        from superset.models.dashboard import Dashboard
        from superset.models.slice import Slice

        from superset import db, security_manager

        username = os.getenv("SUPERSET_ADMIN_USER", "admin")
        owner = security_manager.find_user(username=username)
        if owner is None:
            owner = security_manager.add_user(
                username=username,
                first_name="OpenLake",
                last_name="Admin",
                email="admin@example.com",
                role=security_manager.find_role("Admin"),
                password=os.getenv("SUPERSET_ADMIN_PASSWORD", "admin"),
            )
            if not owner:
                raise RuntimeError("Could not create Superset administrator")
        database = (
            db.session.query(Database).filter_by(uuid=asset_uuid("database", "trino")).one_or_none()
        )
        if database is None:
            database = Database(
                uuid=asset_uuid("database", "trino"), database_name="OpenLake Trino"
            )
            db.session.add(database)
        database.sqlalchemy_uri = "trino://openlake@trino:8080/iceberg/gold"
        database.expose_in_sqllab = True
        database.allow_run_async = False
        db.session.commit()
        datasets = {}
        for key, config in SPEC["datasets"].items():
            dataset = (
                db.session.query(SqlaTable).filter_by(uuid=asset_uuid("dataset", key)).one_or_none()
            )
            if dataset is None:
                dataset = SqlaTable(
                    uuid=asset_uuid("dataset", key),
                    table_name=config["table"],
                    schema="gold",
                    database=database,
                    owners=[owner],
                )
                db.session.add(dataset)
            dataset.sql = config.get("sql")
            dataset.main_dttm_col = config.get("time")
            db.session.commit()
            dataset.fetch_metadata()
            for column in dataset.columns:
                if column.column_name == config.get("time"):
                    column.is_dttm = True
            db.session.commit()
            datasets[key] = dataset
        for board in SPEC["dashboards"]:
            dashboard = (
                db.session.query(Dashboard)
                .filter_by(uuid=asset_uuid("dashboard", board["key"]))
                .one_or_none()
            )
            if dashboard is None:
                dashboard = Dashboard(uuid=asset_uuid("dashboard", board["key"]), owners=[owner])
                db.session.add(dashboard)
            dashboard.dashboard_title = board["title"]
            dashboard.slug = f"openlake-{board['key']}"
            dashboard.published = True
            charts = []
            position = {
                "DASHBOARD_VERSION_KEY": "v2",
                "ROOT_ID": {"id": "ROOT_ID", "type": "ROOT", "children": ["GRID_ID"]},
                "GRID_ID": {
                    "id": "GRID_ID",
                    "type": "GRID",
                    "parents": ["ROOT_ID"],
                    "children": [],
                },
            }
            for index, config in enumerate(board["charts"]):
                dataset = datasets[config["dataset"]]
                form, query = chart_config(
                    config, dataset.id, SPEC["datasets"][config["dataset"]].get("time")
                )
                chart = (
                    db.session.query(Slice)
                    .filter_by(uuid=asset_uuid("chart", config["key"]))
                    .one_or_none()
                )
                if chart is None:
                    chart = Slice(
                        uuid=asset_uuid("chart", config["key"]),
                        datasource_type="table",
                        datasource_id=dataset.id,
                        slice_name=config["title"],
                        viz_type=form["viz_type"],
                        owners=[owner],
                    )
                    db.session.add(chart)
                chart.slice_name = config["title"]
                chart.viz_type = form["viz_type"]
                chart.datasource_id = dataset.id
                chart.datasource_type = "table"
                chart.params = json.dumps(form)
                chart.query_context = json.dumps(query)
                chart.description = board["description"]
                db.session.flush()
                charts.append(chart)
                row, cell = f"ROW-{index}", f"CHART-{index}"
                position["GRID_ID"]["children"].append(row)
                position[row] = {
                    "id": row,
                    "type": "ROW",
                    "parents": ["ROOT_ID", "GRID_ID"],
                    "children": [cell],
                    "meta": {"background": "BACKGROUND_TRANSPARENT"},
                }
                position[cell] = {
                    "id": cell,
                    "type": "CHART",
                    "parents": ["ROOT_ID", "GRID_ID", row],
                    "children": [],
                    "meta": {
                        "chartId": chart.id,
                        "uuid": str(chart.uuid),
                        "sliceName": chart.slice_name,
                        "width": 12,
                        "height": 55,
                    },
                }
            dashboard.slices = charts
            dashboard.position_json = json.dumps(position)
            dashboard.json_metadata = json.dumps(
                {
                    "refresh_frequency": 60,
                    "color_scheme": "supersetColors",
                    "timed_refresh_immune_slices": [],
                    "expanded_slices": {},
                }
            )
            db.session.commit()
        print(
            f"Provisioned {len(SPEC['dashboards'])} dashboards and {sum(len(b['charts']) for b in SPEC['dashboards'])} charts."
        )


if __name__ == "__main__":
    main()
