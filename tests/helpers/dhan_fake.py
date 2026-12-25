"""A made-up Dhan for tests: JWT-shaped tokens, Trade History rows, and a fake transport.

Moved here so no test file imports another (TICKET-945). Every token is invented in the test; the
API shapes are Dhan's own (https://docs.dhanhq.co/docs-export.md, read 18 Dec 2026).
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta


def _b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def made_up_token(client_id: str = "1000000001", exp: datetime | None = None) -> str:
    exp = exp or datetime.now(UTC) + timedelta(hours=20)
    payload = {"iss": "dhan", "dhanClientId": client_id, "exp": int(exp.timestamp())}
    return f"{_b64({'alg': 'HS512', 'typ': 'JWT'})}.{_b64(payload)}.made-up-signature-for-tests"


# The four trades of data/fixtures/duplicates/clean.csv, written by hand as Dhan's Trade History
# API returns them (field names and shapes from the docs' sample response).
def api_trade(n: int, ts: str, side: str, qty: int, price: float) -> dict:
    return {
        "dhanClientId": "1000000001",
        "orderId": f"9000000{n}",
        "exchangeOrderId": f"1100000000{n}",
        "exchangeTradeId": f"5001{n}",
        "transactionType": side,
        "exchangeSegment": "MCX_COMM",
        "productType": "INTRADAY",
        "orderType": "MARKET",
        "customSymbol": "WIDGETOIL 19 NOV 5000 CALL",
        "securityId": "424242",
        "tradedQuantity": qty,
        "tradedPrice": price,
        "isin": "NA",
        "instrument": "OPTFUT",
        "sebiTax": 0.0,
        "stt": 0.0,
        "brokerageCharges": 0.0,
        "serviceTax": 0.0,
        "exchangeTransactionCharges": 0.0,
        "stampDuty": 0.0,
        "createTime": ts,
        "updateTime": ts,
        "exchangeTime": ts,
        "drvExpiryDate": "2026-11-19",
        "drvOptionType": "CALL",
        "drvStrikePrice": 5000.0,
    }


CLEAN_AS_API = [
    api_trade(1, "2026-10-14 09:20:01", "BUY", 100, 52.00),
    api_trade(2, "2026-10-14 10:11:30", "SELL", 100, 52.15),
    api_trade(3, "2026-10-14 13:40:07", "BUY", 200, 51.90),
    api_trade(4, "2026-10-14 14:55:44", "SELL", 200, 52.05),
]


class FakeDhan:
    """Dhan, as far as the client can see it: records every request, answers from a script."""

    def __init__(
        self, trades: list[dict] | None = None, status: int = 200, error: dict | None = None
    ):
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.trades = trades or []
        self.status = status
        self.error = error

    def __call__(self, method: str, url: str, headers: dict[str, str], timeout: float):
        self.calls.append((method, url, dict(headers)))
        if self.error is not None:
            return self.status, json.dumps(self.error).encode()
        if url.endswith("/v2/profile"):
            return 200, json.dumps({"dhanClientId": "1000000001"}).encode()
        page = int(url.rsplit("/", 1)[1]) if "/v2/trades/" in url else 0
        return 200, json.dumps(self.trades if page == 0 else []).encode()


# TICKET-1465: Dhan's consent sign-in for an API key the trader makes himself. The shapes are
# Dhan's own (DhanHQ v2 "Authentication", API key flow), walked live on rikk's account on 25 Dec
# 2026: POST generate-consent answers a consentAppId; Dhan's login page sends him back with a
# tokenId; GET consumeApp-consent answers the day's access token. Every value here is made up.
AUTH_BASE = "https://auth.dhan.co"
APP_KEY = "madeupdhanappkey01"
APP_SECRET = "madeup-dhan-app-secret-0123456789"
CONSENT_APP_ID = "made-up-consent-app-0001"
TOKEN_ID = "made-up-token-id-0001"


class FakeDhanAuth:
    """Dhan's auth host, as far as the consent client can see it: records every request.

    ``generate_status`` and ``consume_status`` script a refusal; ``signed`` is the account Dhan
    says signed in, and ``token`` the access token it hands over."""

    def __init__(
        self,
        *,
        generate_status: int = 200,
        consume_status: int = 200,
        signed: str = "1000000001",
        token: str | None = None,
        expiry: str = "",
        consent_app_ids: tuple[str, ...] = (CONSENT_APP_ID,),
    ):
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.generate_status = generate_status
        self.consume_status = consume_status
        self.signed = signed
        self.token = token or made_up_token(signed)
        self.expiry = expiry
        self._ids = list(consent_app_ids)

    def __call__(self, method: str, url: str, headers: dict[str, str], timeout: float):
        self.calls.append((method, url, dict(headers)))
        if "/app/generate-consent" in url:
            if self.generate_status != 200:
                body = {"status": "error", "errorMessage": "Invalid app credentials"}
                return self.generate_status, json.dumps(body).encode()
            consent_id = self._ids.pop(0) if len(self._ids) > 1 else self._ids[0]
            body = {
                "consentAppId": consent_id,
                "consentAppStatus": "GENERATED",
                "status": "success",
            }
            return 200, json.dumps(body).encode()
        if "/app/consumeApp-consent" in url:
            if self.consume_status != 200:
                body = {"status": "error", "errorMessage": "Token id expired or invalid"}
                return self.consume_status, json.dumps(body).encode()
            body = {
                "dhanClientId": self.signed,
                "dhanClientName": "MADE UP",
                "dhanClientUcc": "MADE1234X",
                "givenPowerOfAttorney": False,
                "accessToken": self.token,
                "expiryTime": self.expiry,
            }
            return 200, json.dumps(body).encode()
        return 404, b"{}"
