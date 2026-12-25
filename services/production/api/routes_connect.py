"""Step 1 of adding his trades: which broker he trades with.

``GET /connect`` draws the seven cards and, folded under "Other broker", the nine named brokers
as taps and a field for any other name. ``POST /connect`` takes the tap (or the typed name) and
goes on to step 2, the upload page, with the broker carried in the address. A broker whose file
Scope can't read yet, and a name not in the list, are counted in ``broker_asked`` for the admin
page. The page asks nothing else and stores nothing of the trader's.

``POST /upload/ask`` is step 2's one tap for such a broker, "Ask Scope to read" it:
one more ``broker_asked`` row, marked as tapped, and back to step 2 saying it was counted.

Each card is a choice, not a jump: he picks one and presses Next, a plain form's submit (a
small script keeps Next off until a pick). Each card's line says the broker's mode, and the
sub-line and the trust row speak of connecting only where some broker's Connect is open to him
(``brokers.open_connects``): a promise about a connection he can't make would claim what Scope
doesn't do. Step 1 sends him on to step 2's Upload tab.
"""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api import brokers
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

TOO_SHORT = "Type at least 3 letters of your broker's name."
NO_PICK = "Pick your broker first."
"""Said when Next is pressed with no card picked (a browser without the form's checks)."""

# Step 1's words, D9-signed by rikk on the ticket, 19 Dec 2026.
CHOOSE = "Pick yours to see how to bring its trades in. If it isn't here, pick Other broker."
CHOOSE_CONNECT = (
    "Pick yours to see how to bring its trades in, from a connection or from its tradebook. "
    "If it isn't here, pick Other broker."
)
TRUST_ROW = (
    "Read-only: Scope never places an order",
    "Your password stays with your broker",
    "Disconnect whenever you like",
)


def _choose(
    request: Request,
    chosen: str | None = None,
    status_code: int = 200,
    error=None,
    typed: str = "",
):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        open_keys = brokers.open_connects(
            development_data=bool(trader is not None and trader.development_data)
        )
    return page(
        request,
        "connect/choose.html",
        status_code=status_code,
        title="Which broker do you trade with?",
        cards=[(b, brokers.card_line(b, open_keys)) for b in brokers.CARDS],
        other_line=brokers.OTHER_LINE,
        others=brokers.OTHERS,
        chosen=chosen,
        typed=typed,
        error=error,
        sub_line=CHOOSE_CONNECT if open_keys else CHOOSE,
        trust=TRUST_ROW if open_keys else (),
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
    if chosen not in brokers.BY_KEY and chosen != brokers.OTHER:
        chosen = None
    typed = ""
    if chosen == brokers.OTHER:  # Change broker from a typed name: the name comes back too
        typed = brokers.clean_name(request.query_params.get("name", "")) or ""
    return _choose(request, chosen, typed=typed)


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
        if not broker and not broker_name.strip():
            return _choose(request, status_code=400, error=NO_PICK)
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
        # A broker that leads with Connect (Dhan) opens its Connect tab where it is open to him.
        trader = current_trader(request, sess)
        first = (
            brokers.first_page(found.key, development_data=trader.development_data)
            if found is not None and trader is not None
            else ""
        )
    if first:
        return RedirectResponse(first, status_code=303)
    query = {"broker": found.key} if found else {"broker": brokers.OTHER, "name": name}
    return RedirectResponse(f"/upload?{urlencode({**query, 'mode': 'upload'})}", status_code=303)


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
    return RedirectResponse(
        f"/upload?{urlencode({**query, 'mode': 'upload', 'asked': '1'})}", status_code=303
    )
