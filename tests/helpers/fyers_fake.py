"""A made-up Fyers API v3 for tests: trades, a sign-in answer, a profile and a fake transport.

Every App ID, secret, token and client ID is invented here. No test calls Fyers. The shapes are
Fyers' own (https://fyers.in/api-docs/v3/, read 20 Dec 2026): ``POST /validate-authcode`` takes
``grant_type``, ``appIdHash`` and ``code`` and answers ``{"s": "ok", "code": 200, "access_token":
..., "refresh_token": ...}``; ``GET /profile`` answers ``{"s": "ok", "data": {"fy_id": ...}}``;
``GET /tradebook`` answers ``{"s": "ok", "tradeBook": [...]}`` with symbol, orderDateTime, side
(1 buy, -1 sell), segment (10 Capital Market, 11 Equity Derivatives, 20 Commodity Derivatives),
exchange (10 NSE, 11 MCX, 12 BSE), productType, tradedQty, tradePrice, tradeValue, orderNumber,
exchangeOrderNo and tradeNumber; an expired or invalid token is code -8, -15, -16 or -17.
"""

from __future__ import annotations

import base64
import json
from urllib.parse import parse_qs, urlparse

APP_ID = "MADEUPAPP1-100"
SECRET_ID = "madeupsecret01"
CLIENT_ID = "ZZ00001"
AUTH_CODE = "madeup.auth.code-01"
REFRESH_TOKEN = "madeuprefreshtoken0123456789"
BASE = "https://api-t1.fyers.in/api/v3"


def a_token(exp: int | None = None) -> str:
    """A made-up day's token, shaped as a JWT so its ``exp`` can be read; signed by nobody."""
    claims = {"sub": "made-up"} if exp is None else {"sub": "made-up", "exp": exp}
    part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"eyJmYWtlIjoxfQ.{part}.madeupsignature"


ACCESS_TOKEN = a_token()


def fyers_trade(
    n: int,
    when: str,
    symbol: str,
    side: int,
    qty: int,
    price: str,
    value: str,
    *,
    segment: int = 11,
    exchange: int = 10,
    product: str = "INTRADAY",
    order: str | None = None,
) -> dict:
    """One trade as Fyers' trade book lists it."""
    return {
        "clientId": CLIENT_ID,
        "symbol": symbol,
        "row": n,
        "orderDateTime": when,
        "orderNumber": order or f"2611000000{n:04d}",
        "tradeNumber": f"5{n:07d}",
        "tradePrice": float(price),
        "tradeValue": float(value),
        "tradedQty": qty,
        "side": side,
        "productType": product,
        "exchangeOrderNo": f"1100000000{n:04d}",
        "segment": segment,
        "exchange": exchange,
        "fyToken": f"10100000{n:04d}",
        "orderTag": "1:Untagged",
        "orderType": 2,
    }


# Made up for these tests: a weekly NIFTY option bought and sold, a SENSEX option, and a monthly
# crude option on MCX. Hand-written, in Fyers' shapes; the same trades as the Trade Book below.
SAME_DAY_AS_FYERS = [
    fyers_trade(1, "11-Nov-2026 09:25:10", "NSE:NIFTY26N1724000CE", 1, 130, "105.5", "13715"),
    fyers_trade(2, "11-Nov-2026 10:40:00", "NSE:NIFTY26N1724000CE", -1, 130, "99.2", "12896"),
    fyers_trade(
        3, "11-Nov-2026 14:05:00", "BSE:SENSEX26N1982000CE", 1, 40, "210", "8400", exchange=12
    ),
    fyers_trade(
        4, "11-Nov-2026 14:50:30", "BSE:SENSEX26N1982000CE", -1, 40, "236.75", "9470", exchange=12
    ),
    fyers_trade(
        5,
        "11-Nov-2026 19:00:00",
        "MCX:CRUDEOIL26DEC7900CE",
        1,
        100,
        "90",
        "9000",
        segment=20,
        exchange=11,
    ),
    fyers_trade(
        6,
        "11-Nov-2026 21:15:00",
        "MCX:CRUDEOIL26DEC7900CE",
        -1,
        100,
        "104.5",
        "10450",
        segment=20,
        exchange=11,
    ),
]
SAME_DAY_AS_TRADE_BOOK = (
    "Report Title,Tradebook report\n"
    "Date Range,From 01/04/2026 to 31/03/2027\n"
    "Client Name,\n"
    "Client ID,\n"
    "PAN,\n"
    "Download Timestamp,11 Nov 2026 11:30:00 PM IST\n"
    "\n"
    "Name,Date and time,Side,Product type,Qty,Traded price,Total value,Segment,"
    "Exchange order ID,FYERS order ID\n"
    'CRUDEOIL26DEC7900CE,"11 Nov 2026, 09:15:00 PM",SELL,Intraday,100,104.5,"10,450.00",'
    "Commodity,1.1E+15,2.6E+13\n"
    'CRUDEOIL26DEC7900CE,"11 Nov 2026, 07:00:00 PM",BUY,Intraday,100,90,"9,000.00",'
    "Commodity,1.1E+15,2.6E+13\n"
    'SENSEX26N1982000CE,"11 Nov 2026, 02:50:30 PM",SELL,Intraday,40,236.75,"9,470.00",'
    "Derivatives,1.1E+15,2.6E+13\n"
    'SENSEX26N1982000CE,"11 Nov 2026, 02:05:00 PM",BUY,Intraday,40,210,"8,400.00",'
    "Derivatives,1.1E+15,2.6E+13\n"
    'NIFTY26N1724000CE,"11 Nov 2026, 10:40:00 AM",SELL,Intraday,130,99.2,"12,896.00",'
    "Derivatives,1.1E+15,2.6E+13\n"
    'NIFTY26N1724000CE,"11 Nov 2026, 09:25:10 AM",BUY,Intraday,130,105.5,"13,715.00",'
    "Derivatives,1.1E+15,2.6E+13\n"
)

TOKEN_EXPIRED = {"s": "error", "code": -15, "message": "made-up: token expired"}


class FakeFyers:
    """Fyers, as far as the client can see it: records every request, answers from a script."""

    def __init__(
        self,
        trades: list[dict] | None = None,
        *,
        fy_id: str = CLIENT_ID,
        status: int = 200,
        error: dict | None = None,
        exchange_status: int = 200,
        exchange_error: dict | None = None,
        token: str = ACCESS_TOKEN,
    ):
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.trades = trades or []
        self.fy_id = fy_id
        self.status = status
        self.error = error
        self.exchange_status = exchange_status
        self.exchange_error = exchange_error
        self.token = token

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        path = urlparse(url).path.removeprefix("/api/v3")
        if path == "/validate-authcode":
            if self.exchange_error is not None:
                return self.exchange_status, json.dumps(self.exchange_error).encode()
            sent = json.loads((body or b"{}").decode())
            assert set(sent) == {"grant_type", "appIdHash", "code"}, sent
            answer = {
                "s": "ok",
                "code": 200,
                "message": "",
                "access_token": self.token,
                "refresh_token": REFRESH_TOKEN,
            }
            return 200, json.dumps(answer).encode()
        if self.error is not None:
            return self.status, json.dumps(self.error).encode()
        if path == "/profile":
            data = {"fy_id": self.fy_id, "name": "MADE UP", "email_id": "made@up.invalid"}
            return 200, json.dumps({"s": "ok", "code": 200, "data": data}).encode()
        if path == "/tradebook":
            answer = {"s": "ok", "code": 200, "message": "", "tradeBook": self.trades}
            return 200, json.dumps(answer).encode()
        return 404, b'{"s": "error", "code": -1}'


def state_of(location: str) -> str:
    """The ``state`` Scope sent Fyers' login, read back off the login address."""
    return parse_qs(urlparse(location).query)["state"][0]


def connect(him, fake: FakeFyers | None = None):
    """Connect Fyers end to end through the fake: the tab's form, then Fyers' way back with the
    state the tab made. Returns the callback's answer."""
    from tests.helpers.connect_frame import through_authorize
    from tests.helpers.form_token import token_for

    him.app.state.fyers_transport = fake or FakeFyers(SAME_DAY_AS_FYERS)
    started = him.post(
        "/connect/fyers",
        data={
            "csrf_token": token_for(him),
            "client_id": CLIENT_ID,
            "app_id": APP_ID,
            "secret_id": SECRET_ID,
        },
        follow_redirects=False,
    )
    started = through_authorize(him, started)
    assert started.status_code == 303, started.text[:300]
    params = {
        "s": "ok",
        "code": "200",
        "auth_code": AUTH_CODE,
        "state": state_of(started.headers["location"]),
    }
    return him.get("/connect/fyers/callback", params=params, follow_redirects=False)
