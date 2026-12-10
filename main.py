from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Annotated, Literal

from clickhouse_connect.driver.asyncclient import AsyncClient
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi_cache import FastAPICache
from fastapi_cache.backends.redis import RedisBackend
from fastapi_cache.decorator import cache
from redis import asyncio as aioredis

from schemas import (
    CategoryPurchases,
    CategoryStats,
    DailyMetric,
    DateRange,
    DynamicsPoint,
    FunnelResponse,
    HealthResponse,
    HeatmapCell,
    ItemStats,
    KpiChange,
    SummaryResponse,
    VisitorsSplit,
)
from scripts import sql_aggregation
from scripts.ch_client import get_async_client
from scripts.config.settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ch_client = await get_async_client()
    redis = None
    try:
        redis = aioredis.from_url(
            f"redis://{settings.redis_host}:{settings.redis_port}"
        )
        FastAPICache.init(RedisBackend(redis), prefix=settings.cache_prefix)
        yield
    finally:
        if redis:
            await redis.close()
        await app.state.ch_client.close()


app = FastAPI(
    title="DataMetric API",
    version="2.3.0",
    lifespan=lifespan,
)


def get_ch_client(request: Request) -> AsyncClient:
    return request.app.state.ch_client


ChClient = Annotated[AsyncClient, Depends(get_ch_client)]
Freq = Literal["day", "week", "month"]


def safe_div(a: float, b: float) -> float:
    if b == 0:
        return 0.0
    return a / b


async def get_period(client: AsyncClient, start: date | None, end: date | None):
    if start is None or end is None:
        first, last = await sql_aggregation.date_range(client)
        start = start or first
        end = end or last
    if start > end:
        raise HTTPException(status_code=422, detail="start must be <= end")
    return start, end


def calc_kpis(totals: dict) -> dict:
    return {
        "visitors": totals["visitors"],
        "sessions": totals["sessions"],
        "buyers": totals["buyers"],
        "orders": totals["orders"],
        "items_purchased": totals["purchases"],
        "items_per_order": safe_div(totals["purchases"], totals["orders"]),
        "cart_rate": safe_div(totals["cart_sessions"], totals["sessions"]),
        "purchase_rate": safe_div(totals["purchase_sessions"], totals["sessions"]),
        "cart_to_purchase": safe_div(
            totals["purchase_sessions"], totals["cart_sessions"]
        ),
    }


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["Health"],
    summary="Check ClickHouse availability",
)
async def health(client: ChClient):
    try:
        result = await client.query("SELECT COUNT(*) FROM events")
        row_count = result.result_rows[0][0]
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={"status": "error", "detail": str(exc)},
        )
    return HealthResponse(status="ok", events_rows=row_count)


@app.get(
    "/stat/funnel",
    response_model=FunnelResponse,
    tags=["Stats"],
    summary="Sales funnel: view → cart → purchase",
)
@cache(expire=300)
async def funnel(client: ChClient):
    total, cart, purchase = await sql_aggregation.funnel_conversion(client)
    return FunnelResponse(
        total_sessions=total, reached_cart=cart, reached_purchase=purchase
    )


@app.get(
    "/stat/purchases-by-category",
    response_model=list[CategoryPurchases],
    tags=["Stats"],
    summary="Number of purchases by product category",
)
@cache(expire=300)
async def purchases_by_category(client: ChClient):
    rows = await sql_aggregation.purchases_by_category(client)
    return [
        CategoryPurchases(category_id=str(row[0]), purchases=row[1]) for row in rows
    ]


@app.get(
    "/stat/daily",
    response_model=list[DailyMetric],
    tags=["Stats"],
    summary="Sessions and transactions by day",
)
@cache(expire=300)
async def daily(client: ChClient):
    rows = await sql_aggregation.daily_metrics(client)
    return [
        DailyMetric(day=str(row[0]), sessions=row[1], transactions=row[2])
        for row in rows
    ]


@app.get(
    "/stat/summary",
    response_model=SummaryResponse,
    tags=["Stats"],
    summary="Summary metrics: items per order, cart abandonment, session duration",
)
@cache(expire=300)
async def summary(client: ChClient):
    (
        duration_avg,
        duration_median,
        duration_max,
    ) = await sql_aggregation.session_duration(client)
    eps_avg, eps_median, eps_max = await sql_aggregation.events_per_session(client)
    return SummaryResponse(
        avg_items_per_transaction=await sql_aggregation.avg_items_per_transaction(
            client
        ),
        cart_abandonment_rate=await sql_aggregation.cart_abandonment_rate(client),
        view_to_cart_rate=await sql_aggregation.view_to_cart_rate(client),
        session_duration_avg=duration_avg,
        session_duration_median=duration_median,
        session_duration_max=duration_max,
        events_per_session_avg=eps_avg,
        events_per_session_median=eps_median,
        events_per_session_max=eps_max,
    )


@app.get(
    "/stat/range",
    response_model=DateRange,
    tags=["Dynamics"],
    summary="First and last day in the data",
)
@cache(expire=300)
async def date_range(client: ChClient):
    start, end = await sql_aggregation.date_range(client)
    return DateRange(start=start, end=end)


@app.get(
    "/stat/dynamics",
    response_model=list[DynamicsPoint],
    tags=["Dynamics"],
    summary="Activity and conversion by day, week or month",
)
@cache(expire=300)
async def dynamics(
    client: ChClient,
    start: date | None = None,
    end: date | None = None,
    freq: Freq = "day",
):
    start, end = await get_period(client, start, end)
    rows = await sql_aggregation.dynamics(client, start, end, freq)

    points = []
    for row in rows:
        r = dict(zip(sql_aggregation.ACTIVITY_COLUMNS, row[1:]))
        points.append(
            DynamicsPoint(
                period=row[0],
                visitors=r["visitors"],
                sessions=r["sessions"],
                views=r["views"],
                carts=r["carts"],
                purchases=r["purchases"],
                orders=r["orders"],
                buyers=r["buyers"],
                cart_rate=safe_div(r["cart_sessions"], r["sessions"]),
                purchase_rate=safe_div(r["purchase_sessions"], r["sessions"]),
                cart_to_purchase=safe_div(r["purchase_sessions"], r["cart_sessions"]),
            )
        )
    return points


@app.get(
    "/stat/compare",
    response_model=list[KpiChange],
    tags=["Dynamics"],
    summary="KPIs for a period vs the previous period of equal length",
)
@cache(expire=300)
async def compare(
    client: ChClient,
    start: date | None = None,
    end: date | None = None,
):
    start, end = await get_period(client, start, end)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - (end - start)

    current = calc_kpis(await sql_aggregation.period_totals(client, start, end))
    previous = calc_kpis(
        await sql_aggregation.period_totals(client, prev_start, prev_end)
    )

    result = []
    for metric, value in current.items():
        change = None
        if previous[metric]:
            change = (value - previous[metric]) / previous[metric]
        result.append(
            KpiChange(
                metric=metric, current=value, previous=previous[metric], change=change
            )
        )
    return result


@app.get(
    "/stat/heatmap",
    response_model=list[HeatmapCell],
    tags=["Dynamics"],
    summary="Events, sessions and purchases by weekday and hour",
)
@cache(expire=300)
async def heatmap(client: ChClient, start: date | None = None, end: date | None = None):
    start, end = await get_period(client, start, end)
    rows = await sql_aggregation.heatmap(client, start, end)
    return [
        HeatmapCell(
            weekday=row[0],
            hour=row[1],
            events=row[2],
            sessions=row[3],
            purchases=row[4],
        )
        for row in rows
    ]


@app.get(
    "/stat/visitors",
    response_model=list[VisitorsSplit],
    tags=["Dynamics"],
    summary="New and returning visitors by period",
)
@cache(expire=300)
async def visitors(
    client: ChClient,
    start: date | None = None,
    end: date | None = None,
    freq: Freq = "day",
):
    start, end = await get_period(client, start, end)
    rows = await sql_aggregation.new_vs_returning(client, start, end, freq)
    return [VisitorsSplit(period=row[0], new=row[1], returning=row[2]) for row in rows]


@app.get(
    "/stat/top-items",
    response_model=list[ItemStats],
    tags=["Dynamics"],
    summary="Best selling items in a period",
)
@cache(expire=300)
async def top_items(
    client: ChClient,
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(20, ge=1, le=200),
):
    start, end = await get_period(client, start, end)
    rows = await sql_aggregation.top_items(client, start, end, limit)
    return [
        ItemStats(
            item_id=row[0],
            views=row[1],
            carts=row[2],
            purchases=row[3],
            view_to_purchase=safe_div(row[3], row[1]),
        )
        for row in rows
    ]


@app.get(
    "/stat/categories",
    response_model=list[CategoryStats],
    tags=["Dynamics"],
    summary="Views and purchases by category in a period",
)
@cache(expire=300)
async def categories(
    client: ChClient,
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(15, ge=1, le=100),
):
    start, end = await get_period(client, start, end)
    rows = await sql_aggregation.categories_in_period(client, start, end, limit)
    return [
        CategoryStats(category_id=str(row[0]), views=row[1], purchases=row[2])
        for row in rows
    ]
