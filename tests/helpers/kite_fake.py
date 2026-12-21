"""A made-up Zerodha Kite Connect for tests: trades, a sign-in answer and a fake transport.

Every key, secret, token and client id is invented in the test. The shapes are Kite Connect's own
(https://kite.trade/docs/connect/v3/orders/ and .../user/, read 18 Dec 2026): ``GET /trades``
answers ``{"status": "success", "data": [...]}`` with trade_id, order_id, exchange,
tradingsymbol, product, average_price, quantity, transaction_type, fill_timestamp and
exchange_timestamp; ``POST /session/token`` answers the user's session with ``user_id`` and
``access_token``; an expired or invalidated token is HTTP 403 with ``error_type`` TokenException.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs

API_KEY = "madeupapikey01"
API_SECRET = "madeupapisecret0123456789"
ACCESS_TOKEN = "madeupaccesstoken0123456789"
CLIENT_ID = "ZZ0001"


def kite_trade(
    n: int,
    when: str,
    symbol: str,
    exchange: str,
    side: str,
    qty: int,
    price: float,
    *,
    order: str | None = None,
) -> dict:
    """One trade as Kite's ``GET /trades`` lists it."""
    return {
        "trade_id": f"9{n:07d}",
        "order_id": order or f"77000000000{n:04d}",
        "exchange": exchange,
        "tradingsymbol": symbol,
        "instrument_token": 100000 + n,
        "product": "MIS",
        "average_price": price,
        "quantity": qty,
        "exchange_order_id": f"88000000000{n:04d}",
        "transaction_type": side,
        "fill_timestamp": when,
        "order_timestamp": when[11:],
        "exchange_timestamp": when,
    }


# The same trades as the Console rows below, made up for these tests: a share bought in two fills
# and sold, and a weekly NIFTY option bought and sold. Hand-written, in Kite's shapes.
SAME_DAY_AS_KITE = [
    kite_trade(1, "2026-11-02 10:05:40", "INFY", "NSE", "BUY", 2, 1530.10, order="771"),
    kite_trade(2, "2026-11-02 10:05:41", "INFY", "NSE", "BUY", 1, 1530.25, order="771"),
    kite_trade(3, "2026-11-02 11:20:09", "INFY", "NSE", "SELL", 3, 1600.00),
    kite_trade(4, "2026-11-02 12:00:00", "NIFTY26N1724000CE", "NFO", "BUY", 65, 102.00),
    kite_trade(5, "2026-11-02 14:00:00", "NIFTY26N1724000CE", "NFO", "SELL", 65, 109.60),
]
SAME_DAY_AS_CONSOLE = (
    "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,"
    "trade_id,order_id,order_execution_time,expiry_date\n"
    "INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,buy,false,2,1530.10,90000001,771,"
    "2026-11-02T10:05:40,\n"
    "INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,buy,false,1,1530.25,90000002,771,"
    "2026-11-02T10:05:41,\n"
    "INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,sell,false,3,1600.00,90000003,770000000000003,"
    "2026-11-02T11:20:09,\n"
    "NIFTY26N1724000CE,,2026-11-02,NFO,FO,,buy,false,65,102.00,90000004,770000000000004,"
    "2026-11-02T12:00:00,2026-11-17\n"
    "NIFTY26N1724000CE,,2026-11-02,NFO,FO,,sell,false,65,109.60,90000005,770000000000005,"
    "2026-11-02T14:00:00,2026-11-17\n"
)


class FakeKite:
    """Kite, as far as the client can see it: records every request, answers from a script."""

    def __init__(
        self,
        trades: list[dict] | None = None,
        *,
        user_id: str = CLIENT_ID,
        status: int = 200,
        error: dict | None = None,
        token_status: int = 200,
    ):
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.trades = trades or []
        self.user_id = user_id
        self.status = status
        self.error = error
        self.token_status = token_status

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        if url.endswith("/session/token"):
            if self.token_status != 200:
                kind = "TokenException" if self.token_status == 403 else "NetworkException"
                answer = {"status": "error", "error_type": kind, "message": "no"}
                return self.token_status, json.dumps(answer).encode()
            sent = parse_qs((body or b"").decode())
            assert set(sent) == {"api_key", "request_token", "checksum"}, sent
            data = {"user_id": self.user_id, "access_token": ACCESS_TOKEN, "user_type": "x"}
            return 200, json.dumps({"status": "success", "data": data}).encode()
        if self.error is not None:
            return self.status, json.dumps(self.error).encode()
        if url.endswith("/user/profile"):
            return 200, json.dumps(
                {"status": "success", "data": {"user_id": self.user_id}}
            ).encode()
        return 200, json.dumps({"status": "success", "data": self.trades}).encode()


TOKEN_EXPIRED = {"status": "error", "error_type": "TokenException", "message": "expired"}


def connect(him):
    """Connect Zerodha end to end through the fake: the tab's form, then Kite's way back with the
    state the tab made. Returns the callback's answer."""
    from urllib.parse import urlparse

    from tests.helpers.connect_frame import through_authorize
    from tests.helpers.form_token import token_for

    him.app.state.kite_transport = FakeKite(SAME_DAY_AS_KITE)
    started = him.post(
        "/connect/zerodha",
        data={
            "csrf_token": token_for(him),
            "client_id": CLIENT_ID,
            "api_key": API_KEY,
            "api_secret": API_SECRET,
        },
        follow_redirects=False,
    )
    started = through_authorize(him, started)
    assert started.status_code == 303, started.text[:300]
    query = parse_qs(urlparse(started.headers["location"]).query)
    state = parse_qs(query["redirect_params"][0])["state"][0]
    params = {"request_token": "madeuprequesttoken", "status": "success", "state": state}
    return him.get("/connect/zerodha/callback", params=params, follow_redirects=False)
