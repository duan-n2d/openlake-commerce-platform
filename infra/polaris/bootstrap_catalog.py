"""Authenticate and idempotently provision the local Polaris catalog."""

from __future__ import annotations

import os
from typing import Any

import requests
from tenacity import retry, stop_after_attempt, wait_fixed


@retry(stop=stop_after_attempt(20), wait=wait_fixed(3), reraise=True)
def request(method: str, url: str, **kwargs: Any) -> requests.Response:
    response = requests.request(method, url, timeout=15, **kwargs)
    if response.status_code >= 500:
        response.raise_for_status()
    return response


def bootstrap_catalog() -> None:
    uri = os.getenv("POLARIS_URI", "http://localhost:8181/api/catalog")
    management = os.getenv("POLARIS_MANAGEMENT_URI", "http://localhost:8181/api/management")
    realm = os.getenv("POLARIS_REALM", "POLARIS")
    name = "commerce"
    token_response = request(
        "POST",
        f"{uri}/v1/oauth/tokens",
        data={
            "grant_type": "client_credentials",
            "client_id": os.getenv("POLARIS_CLIENT_ID", "root"),
            "client_secret": os.getenv("POLARIS_CLIENT_SECRET", "s3cr3t"),
            "scope": "PRINCIPAL_ROLE:ALL",
        },
        headers={"Polaris-Realm": realm},
    )
    token_response.raise_for_status()
    headers = {
        "Authorization": f"Bearer {token_response.json()['access_token']}",
        "Polaris-Realm": realm,
    }

    def manage(method: str, path: str, payload: dict[str, Any] | None = None) -> requests.Response:
        response = request(method, f"{management}/v1/{path}", headers=headers, json=payload)
        if response.status_code != 409:
            response.raise_for_status()
        return response

    existing = request("GET", f"{management}/v1/catalogs/{name}", headers=headers)
    if existing.status_code == 404:
        location = f"s3://{os.getenv('MINIO_BUCKET', 'openlake')}/warehouse"
        endpoint = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
        manage(
            "POST",
            "catalogs",
            {
                "catalog": {
                    "name": name,
                    "type": "INTERNAL",
                    "readOnly": False,
                    "properties": {"default-base-location": location},
                    "storageConfigInfo": {
                        "storageType": "S3",
                        "allowedLocations": [location],
                        "endpoint": endpoint,
                        "endpointInternal": endpoint,
                        "pathStyleAccess": True,
                        "region": "us-east-1",
                        "stsUnavailable": True,
                    },
                }
            },
        )
    else:
        existing.raise_for_status()
    roles = manage("GET", f"catalogs/{name}/catalog-roles").json()["roles"]
    if not any(role["name"] == "pipeline" for role in roles):
        manage("POST", f"catalogs/{name}/catalog-roles", {"catalogRole": {"name": "pipeline"}})
    grants_path = f"catalogs/{name}/catalog-roles/pipeline/grants"
    grants = manage("GET", grants_path).json()["grants"]
    if not any(grant.get("privilege") == "CATALOG_MANAGE_CONTENT" for grant in grants):
        manage("PUT", grants_path, {"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"})
    assignment_path = f"principal-roles/service_admin/catalog-roles/{name}"
    assignments = manage("GET", assignment_path).json()["roles"]
    if not any(role["name"] == "pipeline" for role in assignments):
        manage("PUT", assignment_path, {"catalogRole": {"name": "pipeline"}})
    print(f"Polaris catalog '{name}' is ready.")


if __name__ == "__main__":
    bootstrap_catalog()
