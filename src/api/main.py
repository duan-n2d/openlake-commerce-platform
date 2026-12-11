from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from api.repository import AnalyticsRepository
from common.logging import configure_logging
from release_guard.read import read_net_revenue

configure_logging()

app = FastAPI(
    title="OpenLake Commerce Analytics API",
    version="0.1.0",
    description="Serves gold-layer ecommerce metrics from Trino/Iceberg.",
)


@lru_cache(maxsize=1)
def get_repository() -> AnalyticsRepository:
    return AnalyticsRepository()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "openlake-commerce-api"}


@app.get("/analytics/release-guard/net-revenue")
def guarded_net_revenue(
    date: date,
    currency: str = Query(pattern=r"^[A-Z]{3}$"),
) -> dict[str, Any]:
    return read_net_revenue(date, currency)


@app.get("/analytics/release-guard/card", response_class=HTMLResponse)
def release_guard_card() -> str:
    return (Path(__file__).with_name("release_guard_card.html")).read_text(encoding="utf-8")


@app.get("/metrics/revenue/daily")
def daily_revenue(repo: AnalyticsRepository = Depends(get_repository)) -> list[dict[str, Any]]:
    return repo.daily_revenue()


@app.get("/metrics/orders/realtime")
def realtime_orders(repo: AnalyticsRepository = Depends(get_repository)) -> list[dict[str, Any]]:
    return repo.realtime_orders()


@app.get("/customers/{customer_id}/profile")
def customer_profile(
    customer_id: str, repo: AnalyticsRepository = Depends(get_repository)
) -> dict[str, Any]:
    try:
        return repo.customer_profile(customer_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/campaigns/performance")
def campaign_performance(repo: AnalyticsRepository = Depends(get_repository)) -> list[dict[str, Any]]:
    return repo.campaign_performance()


@app.get("/inventory/risk")
def inventory_risk(repo: AnalyticsRepository = Depends(get_repository)) -> list[dict[str, Any]]:
    return repo.inventory_risk()
