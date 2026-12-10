import logging

from scripts.config.logging import set_logging

set_logging()
logger = logging.getLogger(__name__)

PERIOD_FUNCTIONS = {"day": "toDate", "week": "toMonday", "month": "toStartOfMonth"}
ACTIVITY_COLUMNS = [
    "visitors",
    "sessions",
    "views",
    "carts",
    "purchases",
    "orders",
    "buyers",
    "cart_sessions",
    "purchase_sessions",
]
ACTIVITY_SQL = """
    uniqExact(visitor_id) AS visitors,
    uniqExact(session_id) AS sessions,
    countIf(event_type = 'view') AS views,
    countIf(event_type = 'addtocart') AS carts,
    countIf(event_type = 'transaction') AS purchases,
    uniqExactIf(transaction_id, event_type = 'transaction') AS orders,
    uniqExactIf(visitor_id, event_type = 'transaction') AS buyers,
    uniqExactIf(session_id, event_type = 'addtocart') AS cart_sessions,
    uniqExactIf(session_id, event_type = 'transaction') AS purchase_sessions
"""


async def funnel_conversion(client):
    result = await client.query("""
        SELECT
            uniqExact(session_id) AS total_sessions,
            uniqExactIf(session_id, event_type = 'addtocart') AS reached_cart,
            uniqExactIf(session_id, event_type = 'transaction') AS reached_purchase
        FROM events
    """)
    return result.result_rows[0]


async def events_per_session(client):
    result = await client.query("""
        SELECT avg(cnt), median(cnt), max(cnt)
        FROM (SELECT session_id, count() AS cnt FROM events GROUP BY session_id)
    """)
    return result.result_rows[0]


async def avg_items_per_transaction(client):
    result = await client.query("""
        SELECT avg(item_count)
        FROM (
            SELECT transaction_id, count() AS item_count
            FROM events
            WHERE event_type = 'transaction' AND transaction_id IS NOT NULL
            GROUP BY transaction_id
        )
    """)
    return result.result_rows[0][0]


async def cart_abandonment_rate(client):
    result = await client.query("""
        SELECT (cart_sessions - purchase_sessions) / cart_sessions AS abandonment_rate
        FROM (
            SELECT
                uniqExactIf(session_id, event_type = 'addtocart') AS cart_sessions,
                uniqExactIf(session_id, event_type = 'transaction') AS purchase_sessions
            FROM events
        )
    """)
    return result.result_rows[0][0]


async def view_to_cart_rate(client):
    result = await client.query("""
        SELECT reached_cart / total_sessions AS rate
        FROM (
            SELECT
                uniqExact(session_id) AS total_sessions,
                uniqExactIf(session_id, event_type = 'addtocart') AS reached_cart
            FROM events
        )
    """)
    return result.result_rows[0][0]


async def session_duration(client):
    result = await client.query("""
        SELECT avg(duration), median(duration), max(duration)
        FROM (
            SELECT
                session_id,
                dateDiff('second', min(timestamp), max(timestamp)) AS duration
            FROM events
            GROUP BY session_id
        )
    """)
    return result.result_rows[0]


async def purchases_by_category(client, limit: int = 20):
    result = await client.query(f"""
        WITH item_category AS (
            SELECT item_id, argMax(value, timestamp) AS category_id
            FROM item_properties
            WHERE property = 'categoryid'
            GROUP BY item_id
        )
        SELECT ic.category_id AS category_id, count() AS purchases
        FROM events AS e
        INNER JOIN item_category AS ic ON e.item_id = ic.item_id
        WHERE e.event_type = 'transaction'
        GROUP BY category_id
        ORDER BY purchases DESC
        LIMIT {limit}
    """)
    return result.result_rows


async def daily_metrics(client):
    result = await client.query("""
        SELECT toDate(timestamp) AS day, uniqExact(session_id) AS sessions,
               countIf(event_type = 'transaction') AS transactions
        FROM events
        GROUP BY day
        ORDER BY day
    """)
    return result.result_rows


async def date_range(client):
    result = await client.query(
        "SELECT toDate(min(timestamp)), toDate(max(timestamp)) FROM events"
    )
    return result.result_rows[0]


async def dynamics(client, start, end, freq: str):
    func = PERIOD_FUNCTIONS[freq]
    result = await client.query(
        f"""
        SELECT {func}(timestamp) AS period, {ACTIVITY_SQL}
        FROM events
        WHERE toDate(timestamp) BETWEEN {{start:Date}} AND {{end:Date}}
        GROUP BY period
        ORDER BY period
        """,
        parameters={"start": start, "end": end},
    )
    return result.result_rows


async def period_totals(client, start, end) -> dict:
    result = await client.query(
        f"""
        SELECT {ACTIVITY_SQL}
        FROM events
        WHERE toDate(timestamp) BETWEEN {{start:Date}} AND {{end:Date}}
        """,
        parameters={"start": start, "end": end},
    )
    row = result.result_rows[0]
    return dict(zip(ACTIVITY_COLUMNS, row))


async def heatmap(client, start, end):
    result = await client.query(
        """
        SELECT
            toDayOfWeek(timestamp) AS weekday,
            toHour(timestamp) AS hour,
            count() AS events,
            uniqExact(session_id) AS sessions,
            countIf(event_type = 'transaction') AS purchases
        FROM events
        WHERE toDate(timestamp) BETWEEN {start:Date} AND {end:Date}
        GROUP BY weekday, hour
        ORDER BY weekday, hour
        """,
        parameters={"start": start, "end": end},
    )
    return result.result_rows


async def new_vs_returning(client, start, end, freq: str):
    func = PERIOD_FUNCTIONS[freq]
    result = await client.query(
        f"""
        WITH first_seen AS (
            SELECT visitor_id, min(toDate(timestamp)) AS first_day
            FROM events
            GROUP BY visitor_id
        )
        SELECT
            {func}(e.timestamp) AS period,
            uniqExactIf(e.visitor_id, toDate(e.timestamp) = f.first_day) AS new,
            uniqExactIf(e.visitor_id, toDate(e.timestamp) > f.first_day) AS returning
        FROM events AS e
        INNER JOIN first_seen AS f ON e.visitor_id = f.visitor_id
        WHERE toDate(e.timestamp) BETWEEN {{start:Date}} AND {{end:Date}}
        GROUP BY period
        ORDER BY period
        """,
        parameters={"start": start, "end": end},
    )
    return result.result_rows


async def top_items(client, start, end, limit: int = 20):
    result = await client.query(
        """
        SELECT
            item_id,
            countIf(event_type = 'view') AS views,
            countIf(event_type = 'addtocart') AS carts,
            countIf(event_type = 'transaction') AS purchases
        FROM events
        WHERE toDate(timestamp) BETWEEN {start:Date} AND {end:Date}
        GROUP BY item_id
        ORDER BY purchases DESC, carts DESC
        LIMIT {limit:UInt32}
        """,
        parameters={"start": start, "end": end, "limit": limit},
    )
    return result.result_rows


async def categories_in_period(client, start, end, limit: int = 15):
    result = await client.query(
        """
        WITH item_category AS (
            SELECT item_id, argMax(value, timestamp) AS category_id
            FROM item_properties
            WHERE property = 'categoryid'
            GROUP BY item_id
        )
        SELECT
            ic.category_id AS category_id,
            countIf(e.event_type = 'view') AS views,
            countIf(e.event_type = 'transaction') AS purchases
        FROM events AS e
        INNER JOIN item_category AS ic ON e.item_id = ic.item_id
        WHERE toDate(e.timestamp) BETWEEN {start:Date} AND {end:Date}
        GROUP BY category_id
        ORDER BY purchases DESC
        LIMIT {limit:UInt32}
        """,
        parameters={"start": start, "end": end, "limit": limit},
    )
    return result.result_rows


async def _main():
    from scripts.ch_client import get_async_client

    client = await get_async_client()
    try:
        logger.info("funnel conversion: %s", await funnel_conversion(client))
        logger.info("events per session: %s", await events_per_session(client))
        logger.info(
            "avg items per transaction: %s", await avg_items_per_transaction(client)
        )
        logger.info("cart abandonment rate: %s", await cart_abandonment_rate(client))
        logger.info("view to cart rate: %s", await view_to_cart_rate(client))
        logger.info("session duration: %s", await session_duration(client))
        logger.info("purchases by category: %s", await purchases_by_category(client))
        logger.info("daily metrics: %s", await daily_metrics(client))
    finally:
        await client.close()


if __name__ == "__main__":
    import asyncio

    asyncio.run(_main())
