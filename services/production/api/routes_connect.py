"""Step 1 of adding his trades: which broker he trades with.

``GET /connect`` draws the seven cards and, folded under "Other broker", the nine named brokers
as taps and a field for any other name. ``POST /connect`` takes the tap (or the typed name) and
goes on to step 2, the upload page, with the broker carried in the address. A broker whose file
Scope can't read yet, and a name not in the list, are counted in ``broker_asked`` for the admin
page. The page asks nothing else and stores nothing of the trader's.

``POST /upload/ask`` is step 2's one tap for such a broker, "Ask Scope to read" it:
one more ``broker_asked`` row, marked as tapped, and back to step 2 saying it was counted.

The trust lines are the broker consent's own words, and they show only while some broker's
connection is live: none is yet, and "we fetch your trades" would claim what Scope doesn't do.
"""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.accounts import consent as cs
from services.production.api import brokers
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

TOO_SHORT = "Type at least 3 letters of your broker's name."


def _choose(request: Request, chosen: str | None = None, status_code: int = 200, error=None):
    return page(
        request,
        "connect/choose.html",
        status_code=status_code,
        title="Which broker do you trade with?",
        cards=brokers.CARDS,
        others=brokers.OTHERS,
        chosen=chosen,
        error=error,
        trust=(
            [cs.READ_ONLY_PROMISE, brokers.PASSWORD_STAYS, cs.BROKER_PULL.how_to_stop]
            if brokers.any_connect_live()
            else []
        ),
    )


def _gate(request: Request, sess):
    """Where he goes instead, if not here: signed out to log in, no consent to the consent."""
    trader = current_trader(request, sess)
    if trader is None:
        return RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return RedirectResponse("/consent", status_code=303)
    return None


@router.get("/connect", response_class=HTMLResponse)
def choose_broker(request: Request):
    with make_session(request.app.state.engine) as sess:
        away = _gate(request, sess)
    if away is not None:
        return away
    chosen = request.query_params.get("broker")
    return _choose(request, chosen if chosen in brokers.BY_KEY or chosen == brokers.OTHER else None)


@router.post("/connect")
def pick_broker(
    request: Request,
    csrf_token: str = Form(None),
    broker: str = Form(""),
    broker_name: str = Form(""),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        away = _gate(request, sess)
        if away is not None:
            return away
        if broker == brokers.OTHER:  # the "Other broker" card, without a script: open the fold
            return _choose(request, brokers.OTHER)
        found = brokers.BY_KEY.get(broker) if broker else brokers.find(broker_name)
        name = None
        if found is None:
            name = brokers.clean_name(broker_name)
            if name is None:
                return _choose(request, brokers.OTHER, status_code=400, error=TOO_SHORT)
        if found is None or not found.reader:
            sess.add(
                m.BrokerAsked(
                    broker_key=found.key if found else None,
                    name=name,
                    asked_at=datetime.now(UTC),
                )
            )
            sess.commit()
    query = {"broker": found.key} if found else {"broker": brokers.OTHER, "name": name}
    return RedirectResponse(f"/upload?{urlencode(query)}", status_code=303)


@router.post("/upload/ask")
def ask_for_a_reader(
    request: Request,
    csrf_token: str = Form(None),
    broker: str = Form(""),
    name: str = Form(""),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        away = _gate(request, sess)
        if away is not None:
            return away
        found = brokers.BY_KEY.get(broker)
        kept = brokers.clean_name(name) if broker == brokers.OTHER else None
        if (found is None or found.reader) and kept is None:
            return HTMLResponse("There is no such broker to ask for.", status_code=400)
        sess.add(
            m.BrokerAsked(
                broker_key=found.key if found else None,
                name=kept,
                asked_at=datetime.now(UTC),
                tapped=True,
            )
        )
        sess.commit()
    query = {"broker": found.key} if found else {"broker": brokers.OTHER, "name": kept}
    return RedirectResponse(f"/upload?{urlencode({**query, 'asked': '1'})}", status_code=303)
