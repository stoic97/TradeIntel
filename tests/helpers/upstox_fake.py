"""A made-up Upstox for tests: trades, a sign-in answer and a fake transport.

Every key, secret, token, code and user id is invented in the test. The shapes are Upstox's own
(upstox.com/developer/api-documentation, its Get Token, Get Profile and Get Trades pages, read
18 Dec 2026): ``GET /v2/order/trades/get-trades-for-day`` answers ``{"status": "success", "data":
[...]}`` with exchange, product, trading_symbol, transaction_type, quantity, exchange_timestamp
("03-Aug-2017 15:03:42"), average_price and trade_id; ``POST /v2/login/authorization/token``
answers ``user_id`` and ``access_token`` at the top level; an ended token is HTTP 401. An option's
``trading_symbol`` is in the form of Upstox's Instruments page ("IDEA 22 CE 25 JAN 24").
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs

API_KEY = "madeup-upstox-key-0001"
API_SECRET = "madeupupstoxsecret0123"
ACCESS_TOKEN = "madeupupstoxtoken0123456789"
USER_ID = "ZZ9001"


def as_if_read(monkeypatch) -> None:
    """Run as once Scope reads Upstox's trades (its file map verified). Connect is offered only
    then (the founder's ruling of 19 Dec), so the tests of the connection itself run that way; the
    closed state is held by test_upstox_connect_closed.py against the real registry."""
    from services.production.api import brokers

    monkeypatch.setattr(brokers, "READABLE", brokers.READABLE | {"Upstox"})


CODE = "madeupcode01"


def upstox_trade(
    n: int, when: str, symbol: str, exchange: str, side: str, qty: int, price: float
) -> dict:
    """One trade as Upstox's Get Trades lists it."""
    return {
        "exchange": exchange,
        "product": "I",
        "trading_symbol": symbol,
        "tradingsymbol": symbol,
        "instrument_token": f"{exchange}|{100000 + n}",
        "order_type": "MARKET",
        "transaction_type": side,
        "quantity": qty,
        "exchange_order_id": f"88000000000{n:04d}",
        "order_id": f"77000000000{n:04d}",
        "exchange_timestamp": when,
        "average_price": price,
        "trade_id": str(n),
        "order_ref_id": f"ref{n}",
        "order_timestamp": when,
    }


# The same trades as the report rows below, made up for these tests: a share bought and sold, and
# a NIFTY call bought and sold, all on 2 Nov 2026. Hand-written, in Upstox's shapes.
SAME_DAY_AS_UPSTOX = [
    upstox_trade(1, "02-Nov-2026 10:05:40", "INFY-EQ", "NSE", "BUY", 3, 1530.10),
    upstox_trade(2, "02-Nov-2026 11:20:09", "INFY-EQ", "NSE", "SELL", 3, 1600.00),
    upstox_trade(3, "02-Nov-2026 12:00:00", "NIFTY 24000 CE 17 NOV 26", "NFO", "BUY", 65, 102.00),
    upstox_trade(4, "02-Nov-2026 14:00:00", "NIFTY 24000 CE 17 NOV 26", "NFO", "SELL", 65, 109.60),
]
# The same day as Upstox's own trade report writes it (Reports, then Trade, Download XLSX), in the
# columns the reader reads. Amounts worked by hand: 3 x 1530.10 = 4590.30; 3 x 1600 = 4800;
# 65 x 102 = 6630; 65 x 109.60 = 7124.
SAME_DAY_AS_REPORT = [
    ("02-11-2026", "INFY", "4590.3", "NSE", "EQ", "INFY", "", "", "", "1", "10:05:40", "Buy",
     "3", "1530.1"),
    ("02-11-2026", "INFY", "4800", "NSE", "EQ", "INFY", "", "", "", "2", "11:20:09", "Sell",
     "3", "1600"),
    ("02-11-2026", "NIFTY", "6630", "FON", "FO", "NIFTY", "European Call", "24000", "17-11-2026",
     "3", "12:00:00", "Buy", "65", "102"),
    ("02-11-2026", "NIFTY", "7124", "FON", "FO", "NIFTY", "European Call", "24000", "17-11-2026",
     "4", "14:00:00", "Sell", "65", "109.6"),
]  # fmt: skip


class FakeUpstox:
    """Upstox, as far as the client can see it: records every request, answers from a script."""

    def __init__(
        self,
        trades: list[dict] | None = None,
        *,
        user_id: str = USER_ID,
        status: int = 200,
        token_status: int = 200,
    ):
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.trades = trades or []
        self.user_id = user_id
        self.status = status
        self.token_status = token_status

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        if url.endswith("/v2/login/authorization/token"):
            if self.token_status != 200:
                answer = {"status": "error", "errors": [{"errorCode": "UDAPI100057"}]}
                return self.token_status, json.dumps(answer).encode()
            sent = parse_qs((body or b"").decode())
            assert set(sent) == {
                "code",
                "client_id",
                "client_secret",
                "redirect_uri",
                "grant_type",
            }, sent
            answer = {"user_id": self.user_id, "access_token": ACCESS_TOKEN, "user_type": "x"}
            return 200, json.dumps(answer).encode()
        if self.status != 200:
            answer = {"status": "error", "errors": [{"errorCode": "UDAPI100050"}]}
            return self.status, json.dumps(answer).encode()
        if url.endswith("/v2/user/profile"):
            return 200, json.dumps(
                {"status": "success", "data": {"user_id": self.user_id}}
            ).encode()
        return 200, json.dumps({"status": "success", "data": self.trades}).encode()
