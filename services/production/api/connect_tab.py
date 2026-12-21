"""A broker's Connect tab drawn on the one frame: what every connect route but Dhan's shares.

Zerodha's, Upstox's, Groww's and Fyers' routes each draw ``connect/broker.html`` through
``render`` here, with the frame for their broker from the ``connect_guides`` registry and their
own lines (the connected line, the day he missed, what "sign in again" says). Which state the page
is in is decided here, the same for each: a connection with a live key; for a broker he signs in
to each day, his kept app with no live key, so one button signs him in again; the broker consent
in force not yet reviewed for him; else the frame and its form. A route whose Connect is closed
(Upstox, until its file map is verified) passes ``closed``, its sentence, and nothing else shows.

``agree`` is the one rule for the consent on every one of these routes: pressing Connect is his
agreement (the founder's ruling of 20 Dec 2026 on the epic), recorded once per broker, so a grant
in force for this broker is not recorded again and a withdrawal for this broker alone is followed
by a new grant (``broker_connection.has_grant_in_force(..., broker)``).
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import connect_guides, formatting
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page
from services.production.db import models as m


def gate(request: Request, sess):
    """Where he goes instead, if not here: signed out to log in, no consent to the consent."""
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


def _row(sess, trader: m.Trader, key: str) -> m.BrokerConnection | None:
    return sess.scalars(
        select(m.BrokerConnection).where(
            m.BrokerConnection.trader_id == trader.id, m.BrokerConnection.broker == key
        )
    ).first()


def _app(sess, trader: m.Trader, key: str) -> m.BrokerApp | None:
    return sess.scalars(
        select(m.BrokerApp).where(m.BrokerApp.trader_id == trader.id, m.BrokerApp.broker == key)
    ).first()


def open_to(trader: m.Trader) -> bool:
    """Whether the broker consent in force may be agreed by him: reviewed, or he is a
    development account."""
    try:
        cs.require_reviewed(cs.BROKER_PULL, development_data=trader.development_data)
    except cs.UnreviewedConsentText:
        return False
    return True


def agreeing(sess, trader: m.Trader, key: str) -> bool:
    """Whether his press of Connect is his agreement for this broker: no grant in force for it."""
    return not bc.has_grant_in_force(sess, trader, key)


def render(
    request: Request,
    sess,
    trader: m.Trader,
    key: str,
    *,
    status_code: int = 200,
    again: bool = False,
    closed: str = "",
    **extra,
):
    f = connect_guides.frame_for(key, str(request.base_url))
    row = None if closed else _row(sess, trader, key)
    if row is not None and bc.lapsed(row):
        row = None
    app = None if closed else _app(sess, trader, key)
    open_to_him = open_to(trader)
    account = (row.account if row is not None else None) or (app.client_id if app else None)
    return page(
        request,
        "connect/broker.html",
        status_code=status_code,
        title=f["heading"],
        f=f,
        closed=closed,
        connected=row is not None,
        sign_in_again=(
            row is None and app is not None and open_to_him and f["how"] == connect_guides.OAUTH
        ),
        account_end=account[-4:] if account else None,
        last_fetched=formatting.local_day(row.last_fetched_at)
        if row is not None and row.last_fetched_at is not None
        else None,
        key_ends=formatting.local_day(row.key_expires_at) if row is not None else None,
        open_to_him=open_to_him,
        consent=cs.BROKER_PULL,
        terms=next(b for b in cs.BROKER_PULL.brokers if b.key == key),
        heading=f"Connect {f['name']} again" if again else f["heading"],
        **extra,
    )
