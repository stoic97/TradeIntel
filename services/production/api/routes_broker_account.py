"""Step 3's two actions from the broker chip and the accounts list: Sync now, and the page that
asks before Disconnect, for each broker with a connect page.

``POST /connect/{broker}/fetch`` runs the same fetch as opening Scope, once the sync cooldown has
passed since the last one, and only if none is running (``broker_fetch.fetch_now``,
``zerodha_fetch.fetch_now``). It sends him back to the page he tapped it on, with one word for
what happened; that page says it in a sentence. A key that has ended sends him to connect again,
as a visit does.

``GET /connect/{broker}/disconnect`` asks once, on a page of its own, with no browser pop-up. The
answer posts to that broker's connect page's own disconnect, which deletes that broker's key and
app only.
"""

from __future__ import annotations

from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.api import (
    broker_chip,
    broker_fetch,
    brokers,
    fyers_fetch,
    groww_fetch,
    upstox_fetch,
    zerodha_fetch,
)
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

SYNC = {
    broker_fetch.BROKER: (broker_fetch.fetch_now, broker_fetch.RECONNECT),
    zerodha_fetch.BROKER: (zerodha_fetch.fetch_now, zerodha_fetch.RECONNECT),
    upstox_fetch.BROKER: (upstox_fetch.fetch_now, upstox_fetch.RECONNECT),
    groww_fetch.BROKER: (groww_fetch.fetch_now, groww_fetch.RECONNECT),
    fyers_fetch.BROKER: (fyers_fetch.fetch_now, fyers_fetch.RECONNECT),
}
"""Each connected broker's Sync now, and where an ended key sends him."""


def _failed_kind(sess, trader: m.Trader, broker: str) -> str | None:
    """How the last sync that did not finish was kept (``broker_connection.SYNC_FAILED``)."""
    return sess.scalars(
        select(m.BrokerConnection.fetch_failed).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == broker
        )
    ).first()


def _back(back: str) -> str:
    """A path on this site only: anything with a scheme, a host or a leading // goes home."""
    parts = urlsplit(back or "/")
    if parts.scheme or parts.netloc or not back.startswith("/") or back.startswith("//"):
        return "/"
    return parts.path or "/"


@router.post("/connect/{broker}/fetch")
def fetch_now(request: Request, broker: str, csrf_token: str = Form(None), back: str = Form("/")):
    if broker not in SYNC:
        return HTMLResponse("Not found", status_code=404)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    sync, reconnect = SYNC[broker]
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        answer = sync(request, sess, trader)
        kind = _failed_kind(sess, trader, broker) if answer == broker_fetch.FAILED else None
        if kind in ("not_carried", "out_of_time"):
            # The broker answered: his record, or the time the sync had, is what stopped it.
            answer = kind
    if answer == broker_fetch.AGAIN:
        return RedirectResponse(reconnect, status_code=303)
    if answer == broker_fetch.NONE:
        return RedirectResponse(broker_chip.WHERE[broker], status_code=303)
    query = urlencode({"fetch": answer, "broker": broker})
    return RedirectResponse(f"{_back(back)}?{query}", status_code=303)


@router.get("/connect/{broker}/disconnect", response_class=HTMLResponse)
def ask_before_disconnect(request: Request, broker: str):
    if broker not in SYNC:
        return HTMLResponse("Not found", status_code=404)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
    name = brokers.BY_KEY[broker].name
    return page(
        request,
        "connect/disconnect.html",
        title=broker_chip.DISCONNECT.format(broker=name),
        ask=broker_chip.ASK.format(broker=name),
        where=broker_chip.WHERE[broker],
    )
