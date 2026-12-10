from datetime import date

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    events_rows: int


class FunnelResponse(BaseModel):
    total_sessions: int
    reached_cart: int
    reached_purchase: int


class CategoryPurchases(BaseModel):
    category_id: str
    purchases: int


class DailyMetric(BaseModel):
    day: str
    sessions: int
    transactions: int


class SummaryResponse(BaseModel):
    avg_items_per_transaction: float
    cart_abandonment_rate: float
    view_to_cart_rate: float
    session_duration_avg: float
    session_duration_median: float
    session_duration_max: float
    events_per_session_avg: float
    events_per_session_median: float
    events_per_session_max: float


class DateRange(BaseModel):
    start: date
    end: date


class DynamicsPoint(BaseModel):
    period: date
    visitors: int
    sessions: int
    views: int
    carts: int
    purchases: int
    orders: int
    buyers: int
    cart_rate: float
    purchase_rate: float
    cart_to_purchase: float


class KpiChange(BaseModel):
    metric: str
    current: float
    previous: float
    change: float | None


class HeatmapCell(BaseModel):
    weekday: int
    hour: int
    events: int
    sessions: int
    purchases: int


class VisitorsSplit(BaseModel):
    period: date
    new: int
    returning: int


class ItemStats(BaseModel):
    item_id: int
    views: int
    carts: int
    purchases: int
    view_to_purchase: float


class CategoryStats(BaseModel):
    category_id: str
    views: int
    purchases: int
