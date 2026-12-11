"""Invoke the real MCP stdio transport and compare it with the API at one stable checkpoint."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import requests
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("state", "release_id", "formula_version", "as_of", "currency", "net_revenue_minor", "generation")


async def compare(date: str, currency: str) -> dict:
    api_url = os.getenv("OPENLAKE_API_URL", "http://localhost:8000").rstrip("/")
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "scripts/release_guard_mcp.py")],
        env={"OPENLAKE_API_URL": api_url},
    )
    async with Client(params) as client:
        tools = await client.list_tools()
        if [tool.name for tool in tools.tools] != ["get_net_revenue"]:
            raise RuntimeError("unexpected MCP tool list")
        result = await client.call_tool("get_net_revenue", {"date": date, "currency": currency})
        if result.is_error:
            raise RuntimeError(f"MCP tool failed: {result.content}")
        payload = result.structured_content
        if payload is None and len(result.content) == 1 and result.content[0].type == "text":
            payload = json.loads(result.content[0].text)
        if isinstance(payload, dict) and set(payload) == {"result"}:
            payload = payload["result"]
    response = requests.get(
        f"{api_url}/analytics/release-guard/net-revenue",
        params={"date": date, "currency": currency}, timeout=10,
    )
    response.raise_for_status()
    direct = response.json()
    if not isinstance(payload, dict) or any(payload.get(field) != direct.get(field) for field in FIELDS):
        raise AssertionError({"mcp": payload, "api": direct})
    return {"transport": "stdio", "tool": "get_net_revenue", "mcp": payload, "api": direct,
            "equal_fields": list(FIELDS)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default="2026-12-11")
    parser.add_argument("--currency", default="USD")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(compare(args.date, args.currency))))


if __name__ == "__main__":
    main()
