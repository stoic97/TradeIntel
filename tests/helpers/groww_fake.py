"""A made-up Groww for tests: orders, their trades, the user profile, and a fake transport.

Every token is invented in the test. The API shapes are Groww's own
(https://groww.in/trade-api/docs/curl, read 18 Dec 2026): Get Order List
(``GET /v1/order/list``), Get Trades for Order (``GET /v1/order/trades/{groww_order_id}``) and
Get User Profile (``GET /v1/user/detail``), each answering ``{"status", "payload"}``.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

UCC = "924189"


def api_order(
    order_id: str,
    symbol: str,
    side: str,
    qty: int,
    *,
    status: str = "EXECUTED",
    segment: str = "CASH",
    exchange: str = "NSE",
) -> dict:
    return {
        "groww_order_id": order_id,
        "trading_symbol": symbol,
        "order_status": status,
        "remark": "Order placed successfully",
        "quantity": qty,
        "price": 0,
        "trigger_price": 0,
        "filled_quantity": qty if status == "EXECUTED" else 0,
        "remaining_quantity": 0,
        "average_fill_price": 0,
        "deliverable_quantity": qty,
        "amo_status": "NA",
        "validity": "DAY",
        "exchange": exchange,
        "order_type": "MARKET",
        "transaction_type": side,
        "segment": segment,
        "product": "CNC",
        "created_at": "2026-11-02T09:30:00",
        "exchange_time": "2026-11-02T09:30:00",
        "trade_date": "2026-11-02T00:00:00Z",
        "order_reference_id": f"Ab-{order_id}",
    }


def api_trade(
    order_id: str,
    n: int,
    symbol: str,
    side: str,
    qty: int,
    price: float,
    when_utc: str,
    *,
    isin: str = "INE002A01018",
    segment: str = "CASH",
    exchange: str = "NSE",
) -> dict:
    return {
        "price": price,
        "isin": isin,
        "quantity": qty,
        "groww_order_id": order_id,
        "groww_trade_id": f"T{order_id}{n}",
        "exchange_trade_id": f"X{order_id}{n}",
        "exchange_order_id": f"E{order_id}",
        "trade_status": "COMPLETED",
        "trading_symbol": symbol,
        "remark": "Trade executed successfully",
        "exchange": exchange,
        "segment": segment,
        "product": "CNC",
        "transaction_type": side,
        "created_at": when_utc,
        "trade_date_time": when_utc,
        "settlement_number": "SETTLE1",
    }


# The two RELIANCE orders of scripts/make_groww_fixture.py, written by hand as Groww's API returns
# them: bought 10 for 25000 at 09:31 IST, sold 10 for 25210.5 at 14:45 IST, both on 2 Nov 2026.
# The sale fills in two trades (6 and 4), so the order's value is the sum of its fills.
RELIANCE_ORDERS = [
    api_order("G1", "RELIANCE", "BUY", 10),
    api_order("G2", "RELIANCE", "SELL", 10),
]
RELIANCE_TRADES = {
    "G1": [api_trade("G1", 1, "RELIANCE", "BUY", 10, 2500.0, "2026-11-02T04:01:00Z")],
    "G2": [
        api_trade("G2", 1, "RELIANCE", "SELL", 6, 2521.05, "2026-11-02T09:15:00Z"),
        api_trade("G2", 2, "RELIANCE", "SELL", 4, 2521.05, "2026-11-02T09:15:00Z"),
    ],
}


class FakeGroww:
    """Groww, as far as the client can see it: records every request, answers from a script."""

    def __init__(
        self,
        orders: list[dict] | None = None,
        trades: dict[str, list[dict]] | None = None,
        *,
        status: int = 200,
        ucc: str = UCC,
        page_size: int = 100,
    ):
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.orders = orders if orders is not None else []
        self.trades = trades if trades is not None else {}
        self.status = status
        self.ucc = ucc
        self.page_size = page_size

    def __call__(self, method: str, url: str, headers: dict[str, str], timeout: float):
        self.calls.append((method, url, dict(headers)))
        if self.status != 200:
            return self.status, json.dumps({"status": "FAILURE"}).encode()
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        page = int(query.get("page", "0"))
        if parts.path == "/v1/user/detail":
            payload: dict = {
                "vendor_user_id": "made-up",
                "ucc": self.ucc,
                "nse_enabled": True,
                "bse_enabled": True,
                "ddpi_enabled": False,
                "active_segments": ["CASH", "FNO"],
            }
        elif parts.path == "/v1/order/list":
            mine = [o for o in self.orders if o["segment"] == query.get("segment")]
            size = int(query.get("page_size", "100"))
            payload = {"order_list": mine[page * size : (page + 1) * size]}
        elif parts.path.startswith("/v1/order/trades/"):
            order_id = parts.path.rsplit("/", 1)[1]
            size = int(query.get("page_size", "50"))
            mine = self.trades.get(order_id, [])
            payload = {"trade_list": mine[page * size : (page + 1) * size]}
        else:
            return 404, b"{}"
        return 200, json.dumps({"status": "SUCCESS", "payload": payload}).encode()
