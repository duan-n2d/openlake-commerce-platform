"""Superset authentication, managed asset discovery, and native export validation."""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import requests

ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = ROOT / "superset/dashboards/commerce.json"


def asset_uuid(kind: str, key: str) -> str:
    return str(
        uuid5(NAMESPACE_URL, f"https://github.com/duan-n2d/openlake-commerce-platform/{kind}/{key}")
    )


class SupersetClient:
    def __init__(self, url: str | None = None):
        self.url = (url or os.getenv("SUPERSET_URL", "http://superset:8088")).rstrip("/")
        self.session = requests.Session()
        login = self.request(
            "POST",
            "/api/v1/security/login",
            json={
                "username": os.getenv("SUPERSET_ADMIN_USER", "admin"),
                "password": os.getenv("SUPERSET_ADMIN_PASSWORD", "admin"),
                "provider": "db",
                "refresh": True,
            },
        ).json()
        self.session.headers["Authorization"] = f"Bearer {login['access_token']}"
        csrf = self.request("GET", "/api/v1/security/csrf_token/").json()["result"]
        self.session.headers["X-CSRFToken"] = csrf

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        response = self.session.request(method, f"{self.url}{path}", timeout=120, **kwargs)
        if not response.ok:
            raise RuntimeError(
                f"Superset {method} {path}: {response.status_code} {response.text[:1000]}"
            )
        return response

    def list(self, resource: str) -> list[dict]:
        page, rows = 0, []
        while True:
            payload = self.request(
                "GET",
                f"/api/v1/{resource}/",
                params={"q": json.dumps({"page": page, "page_size": 100})},
            ).json()
            rows.extend(payload["result"])
            if len(rows) >= payload["count"]:
                return rows
            page += 1

    def assets(self) -> list[dict]:
        specification = json.loads(SPEC_PATH.read_text())
        boards = {board["slug"]: board for board in self.list("dashboard")}
        found = []
        for spec in specification["dashboards"]:
            slug = f"openlake-{spec['key']}"
            if slug not in boards:
                raise AssertionError(f"Managed dashboard is missing: {slug}")
            detail = self.request("GET", f"/api/v1/dashboard/{boards[slug]['id']}").json()["result"]
            position = json.loads(detail["position_json"])
            cells = [
                cell["meta"]
                for cell in position.values()
                if isinstance(cell, dict) and cell.get("type") == "CHART"
            ]
            expected = {asset_uuid("chart", chart["key"]): chart for chart in spec["charts"]}
            assert {cell["uuid"] for cell in cells} == set(expected), slug
            charts = []
            for cell in cells:
                chart = self.request("GET", f"/api/v1/chart/{cell['chartId']}").json()["result"]
                charts.append(
                    {
                        "id": cell["chartId"],
                        "uuid": cell["uuid"],
                        "spec": expected[cell["uuid"]],
                        "chart": chart,
                    }
                )
            found.append(
                {
                    "id": boards[slug]["id"],
                    "uuid": asset_uuid("dashboard", spec["key"]),
                    "slug": slug,
                    "spec": spec,
                    "charts": charts,
                }
            )
        return found

    def verify_queries(self, assets: list[dict]) -> int:
        count = 0
        for board in assets:
            for chart in board["charts"]:
                context = chart["chart"].get("query_context")
                if isinstance(context, str):
                    context = json.loads(context)
                if not context:
                    raise AssertionError(f"Missing query context: {chart['spec']['key']}")
                context["force"] = True
                result = self.request("POST", "/api/v1/chart/data", json=context).json()
                assert result["result"] and all(
                    item["status"] == "success" for item in result["result"]
                ), result
                assert result["result"][0]["data"], chart["spec"]["key"]
                count += 1
        return count

    def export(self, assets: list[dict], path: Path) -> None:
        response = self.request(
            "GET",
            "/api/v1/dashboard/export/",
            params={"q": json.dumps([board["id"] for board in assets])},
        )
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
            assert len(
                [name for name in names if "/dashboards/" in name and name.endswith(".yaml")]
            ) == len(assets), names
            assert any(name.endswith("metadata.yaml") for name in names)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)

    def import_bundle(self, path: Path) -> None:
        with path.open("rb") as stream:
            self.request(
                "POST",
                "/api/v1/dashboard/import/",
                files={"formData": (path.name, stream, "application/zip")},
                data={"overwrite": "true"},
            )
