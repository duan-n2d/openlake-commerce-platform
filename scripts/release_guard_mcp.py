"""Read-only local MCP tool backed by the Release Guard FastAPI route."""

from __future__ import annotations

import os

import requests
from mcp.server import MCPServer

mcp = MCPServer("OpenLake Release Guard")
API_URL = os.getenv("OPENLAKE_API_URL", "http://localhost:8000").rstrip("/")


@mcp.tool()
def get_net_revenue(date: str, currency: str) -> dict:
    """Read the currently approved net revenue for a UTC day and currency."""
    response = requests.get(
        f"{API_URL}/analytics/release-guard/net-revenue",
        params={"date": date, "currency": currency}, timeout=10,
    )
    response.raise_for_status()
    return response.json()


if __name__ == "__main__":
    mcp.run(transport="stdio")
