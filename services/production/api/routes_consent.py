"""The consent screen, the ledger, and withdrawal.

Consent is checked by a dependency on every path that touches a trader's data, not
by remembering to check. ``require_consent`` is what the upload route and everything
downstream of it sit behind, so the route simply cannot be reached without a current
grant for DIAGNOSIS.

A withdrawal is a new row. Nothing is edited and nothing is deleted, so the ledger
reads as a history: granted on this date, withdrawn on that one, with the wording
shown at each point.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s

router = APIRouter()


def _latest_events(sess, trader: m.Trader) -> dict[s.ConsentPurpose, m.ConsentEvent]:
    """The latest decision per purpose on the agreement as a whole: a withdrawal for one broker
    alone (a single Disconnect while another broker stays connected) is not one."""
    events = sess.scalars(
        select(m.ConsentEvent)
        .where(m.ConsentEvent.trader_id == trader.id)
        .order_by(m.ConsentEvent.id)
    ).all()
    return {event.purpose: event for event in events if not bc.for_one_broker(event)}


def consent_state(sess, trader: m.Trader) -> dict[s.ConsentPurpose, bool]:
    """The latest decision per purpose. Absent means never asked.

    A grant counts only against the text in force: he agreed to the words he was shown,
    so a new version asks again, and every gate reads this one answer.
    """
    return {
        purpose: event.granted and event.terms_version == cs.version_in_force(purpose)
        for purpose, event in _latest_events(sess, trader).items()
    }


def _grants_on_an_older_text(sess, trader: m.Trader) -> set[s.ConsentPurpose]:
    return {
        purpose
        for purpose, event in _latest_events(sess, trader).items()
        if event.granted and event.terms_version != cs.version_in_force(purpose)
    }


def trader_now() -> datetime:
    """The time where the trader is, which the exchanges' session times are written in."""
    return datetime.now(ZoneInfo("Asia/Kolkata"))


def trader_today() -> date:
    """Today where the trader is, so an upload just after midnight IST is not yesterday."""
    return trader_now().date()


def upload_page(
    request: Request,
    status_code: int = 200,
    error: str | None = None,
    read_again_id: int | None = None,
    broker: str | None = None,
    name: str | None = None,
):
    """The upload form, with its download date starting at today (definitions 1).

    Beside it, the demo file (TICKET-842) - unless he already has a record of his own,
    which the demo would hide. Given an import, the offer to read its file again
    (TICKET-844), under the refusal that sent him there.
    """
    from services.production import demo
    from services.production.api import brokers

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        demo_offered = trader is not None and not demo.has_real_record(sess, trader)
    chosen_broker = brokers.chosen(
        broker or request.query_params.get("broker"), name or request.query_params.get("name")
    )
    # A broker's Connect sits beside its upload as a second tab where it is open to him
    # (brokers.connect_page); an upload-only broker, or one not open yet, has no tabs.
    connect_href = (
        brokers.connect_page(chosen_broker["key"], development_data=trader.development_data)
        if trader is not None and chosen_broker is not None
        else ""
    )
    change_query = {"broker": chosen_broker["key"]} if chosen_broker else {}
    if chosen_broker and chosen_broker["broker"] is None:
        change_query["name"] = chosen_broker["name"]
    return page(
        request,
        "upload.html",
        status_code=status_code,
        title="Upload your tradebook",
        error=error,
        read_again_id=read_again_id,
        today=trader_today().isoformat(),
        demo_offered=demo_offered,
        chosen_broker=chosen_broker,
        guide=brokers.guide_for(chosen_broker),
        columns_line=(
            brokers.NO_CHECKED_READER.format(name=chosen_broker["name"]) if chosen_broker else ""
        ),
        asked=request.query_params.get("asked") == "1",
        connect_href=connect_href,
        ways=(
            chosen_broker["broker"].ways
            if chosen_broker and chosen_broker["broker"] and connect_href
            else ()
        ),
        connect_line=(
            brokers.CONNECT_OR_UPLOAD.format(name=chosen_broker["name"])
            if chosen_broker and connect_href
            else ""
        ),
        change_href=f"/connect?{urlencode(change_query)}",
    )


def has_diagnosis_consent(sess, trader: m.Trader) -> bool:
    return consent_state(sess, trader).get(s.ConsentPurpose.DIAGNOSIS, False)


def _reviewed_text_or_closed(request: Request, trader: m.Trader):
    """The consent text, or the page to show when it may not be published yet.

    The gate is PRD section 10's release gate and does not move: an unreviewed
    promise is one nobody has checked we can keep, so a real account is refused.
    What changed here is the shape of the refusal. ``require_reviewed`` raises,
    nothing caught it, and the trader got "Internal Server Error" -- a product whose
    whole claim is telling people what it cannot do, telling them nothing at all.
    An earlier test asserted that 500 and called it "refused, loudly", which it was.
    Loud is not the same as legible.

    503 rather than 403: the account is allowed to upload, the service is not ready
    to accept it. That distinction is for whoever reads the logs; the page says it
    in words for whoever reads the screen.
    """
    try:
        return cs.require_reviewed(cs.CURRENT, development_data=trader.development_data), None
    except cs.UnreviewedConsentText:
        return None, page(request, "not_open.html", status_code=503, title="Not open yet")


@router.get("/consent", response_class=HTMLResponse)
def consent_form(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        text, closed = _reviewed_text_or_closed(request, trader)
        if closed is not None:
            return closed
        return page(
            request,
            "consent.html",
            title="Before you upload",
            text=text,
            state=consent_state(sess, trader),
            asked_again=bool(_grants_on_an_older_text(sess, trader)),
        )


@router.post("/consent")
def consent_submit(
    request: Request,
    diagnosis: str = Form(None),
    engine_testing: str = Form(None),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        text, closed = _reviewed_text_or_closed(request, trader)
        if closed is not None:
            return closed

        if diagnosis is None:
            return page(
                request,
                "consent.html",
                status_code=400,
                title="Before you upload",
                text=text,
                state=consent_state(sess, trader),
                asked_again=bool(_grants_on_an_older_text(sess, trader)),
                error=(
                    "Without the first one there is nothing for Scope to do. "
                    "You can close this page and nothing is kept."
                ),
            )

        chosen = {"diagnosis": True, "engine_testing": engine_testing is not None}
        now = datetime.now(UTC)
        older = _grants_on_an_older_text(sess, trader)
        for purpose in text.purposes:
            if not chosen.get(purpose.key):
                # Left empty, an old grant has to end here, or it stays the latest
                # word on this purpose in his ledger.
                if purpose.enum in older:
                    sess.add(
                        m.ConsentEvent(
                            trader_id=trader.id,
                            purpose=purpose.enum,
                            scope="v1",
                            terms_version=text.version,
                            granted=False,
                            at=now,
                            method="web",
                            wording_shown=f"[not renewed] {purpose.title}",
                        )
                    )
                continue
            sess.add(
                m.ConsentEvent(
                    trader_id=trader.id,
                    purpose=purpose.enum,
                    scope="v1",
                    terms_version=text.version,
                    granted=True,
                    at=now,
                    method="web",
                    wording_shown=cs.wording_for(purpose, text),
                )
            )
        sess.commit()
    return RedirectResponse("/" if older else "/connect", status_code=303)


@router.get("/settings/consent", response_class=HTMLResponse)
def consent_ledger(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        events = sess.scalars(
            select(m.ConsentEvent)
            .where(m.ConsentEvent.trader_id == trader.id)
            .order_by(m.ConsentEvent.id.desc())
        ).all()
        return page(
            request,
            "consent_ledger.html",
            title="What you agreed to",
            events=events,
            text=cs.CURRENT,
            state=consent_state(sess, trader),
        )


@router.post("/settings/consent/withdraw")
def consent_withdraw(request: Request, purpose: str = Form(...), csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        chosen = cs.CURRENT.purpose(purpose)
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=chosen.enum,
                scope="v1",
                terms_version=cs.CURRENT.version,
                granted=False,
                at=datetime.now(UTC),
                method="web",
                wording_shown=f"[withdrawn] {chosen.title}",
            )
        )
        sess.commit()
    return RedirectResponse("/settings/consent", status_code=303)


@router.get("/upload", response_class=HTMLResponse)
def upload_placeholder(request: Request):
    """Phase 2D builds this. It exists now so consent has something to gate."""
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        development_data = trader.development_data
    # A link naming only the broker (the accounts menu, connect again, a nudge) opens its
    # Connect tab where Connect is open to him; step 1 and every upload link say mode=upload.
    if request.query_params.get("mode") != "upload":
        from services.production.api import brokers

        connect_href = brokers.connect_page(
            request.query_params.get("broker", ""), development_data=development_data
        )
        if connect_href:
            return RedirectResponse(connect_href, status_code=303)
    return upload_page(request)
