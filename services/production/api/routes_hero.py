"""The hero screens, at /scope/hero/<key> (the founder's ruling of 17 Dec 2026, in place of the
unbuilt frame): one route and one template for every screen declared in scope_map.HEROES.

The record is the report's own, under the report's period and book filter, read exactly as the
clock page and Your numbers read it (routes_mirror.load_record), so every figure on a screen is
theirs for the same period and book. Nothing is computed here (heroes.build).

Each screen ends on "Set this as my rule", to Set a rule on this screen's own kinds and back here.
The rule keeps the screen's key, and the screen shows first the rules set from it, counted over
his whole record as the Rules page counts them (routes_rules.counted), then one line for his
others: rules are his, not a book's or an account's (ruling (a), 20 Dec 2026).

Every screen asks "Does this match your trading?" once per upload, and the answer is kept against
the screen's key and the upload (``POST /scope/hero/<key>/feedback``); "Change" changes the latest
answer on this upload. The sample draws the same screen through its own wrapper (routes_sample),
read-only, and asks nothing.

Serving a screen to a signed-in trader notes that he opened it (``fact_reads.record_hero``), once
per upload, period and book, as a fact page is noted, so Home's "M of N opened" counts it
(``found_pages.for_home``). Nothing is noted on the sample or the demo."""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production import demo
from services.production.api import fact_reads, formatting
from services.production.api import heroes as H
from services.production.api import report_filter as RF
from services.production.api import routes_rules as RR
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.api.routes_mirror import is_sample, load_record, reader
from services.production.ctr.intake import outcomes, persist
from services.production.db.session import make_session
from services.production.mirror import feedback as FB
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.rules import adherence as A

router = APIRouter()

CHANGE = "change"
"""The ``feedback`` query value that asks the question again, for "Change"."""


def _earlier(sess, request: Request, imp) -> H.Record | None:
    """The reading before this upload, its trades under the same filter, for each number's
    "was": past any reading of this upload's own file again (``persist.reading_before_upload``).
    None for the sample, for a first upload, and for one file only ever read again."""
    if is_sample(request):
        return None
    before = persist.reading_before_upload(sess, imp)
    if before is None:
        return None
    trader = reader(request, sess)
    trips, _imp = loader.load_for(sess, trader, before, current=False)
    chosen = getattr(request.state, "report_chosen", None)
    shown = RF.apply(trips, chosen, None) if chosen is not None else trips
    if not shown:
        return None
    return H.Record(
        shown,
        before,
        SF.record_context(shown, unit=outcomes.unit_of(before)),
        loader.expiries_for(sess, before),
    )


@router.get("/scope/hero/{key}", response_class=HTMLResponse)
def hero_screen(request: Request, key: str):
    if key not in SM.HERO:
        raise HTTPException(status_code=404)  # the Not found page, with its way Home
    early, record = load_record(request)
    if early is not None:
        return early
    trips, imp, context = record
    _note_read(request, imp, key)
    # Every book as printed across his history, as home reads it, so a screen's books chart is
    # home's to the rupee under any period (books_chart.build).
    history = getattr(request.state, "history", None) or trips
    context["printed_history"] = formatting.printed_record(history)
    # The held block says a part of the one held set against the whole record's.
    context[H.HELD_WHOLE] = mx.held_past_day(history).count
    with make_session(request.app.state.engine) as sess:
        expiries = loader.expiries_for(sess, imp)
        earlier = _earlier(sess, request, imp)
        his = mine = None
        if not is_sample(request):
            trader = reader(request, sess)
            his = RR.counted(sess, trader)[0]
            mine = RR.from_screen(sess, trader, key)
    hero = SM.HERO[key]
    screen = H.build(
        key, H.Record(trips, imp, context, expiries, dict(request.query_params)), earlier
    )
    return page(
        request,
        "scope/hero/frame.html",
        title=hero.screen_title,
        screen=screen,
        # Its way back is Home, the page with the dial, however the screen was reached; the
        # sample's wrapper keeps it inside /sample.
        back={"href": SM.home_href(), "title": "Home"},
        imp=imp,
        rules=_rules_place(request, key, his, mine or set()),
        **_feedback_context(request, key, request.query_params.get("feedback") == CHANGE),
    )


def _note_read(request: Request, imp, key: str) -> None:
    """Noted when the screen is served, as a fact page is (routes_mirror._note_fact_read), under
    the period and book he is reading through. Never for the sample or the demo: neither is a
    reading of his own trades."""
    if is_sample(request) or demo.is_demo(imp):
        return
    chosen = getattr(request.state, "report_chosen", None)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return
        fact_reads.record_hero(
            sess,
            trader,
            imp,
            key,
            chosen.period if chosen else RF.ALL,
            chosen.book if chosen else None,
        )


def _rules_place(
    request: Request, key: str, counts: list[A.Count] | None, mine: set[int]
) -> dict | None:
    """What the rule place draws: the way to Set a rule and back, the current rules he set from
    this screen (`mine`, the ids that keep its key; an earlier one a newer one replaced is on the
    Rules page), how many of his other current rules there are, and whether he has just saved
    one here, today. None on the sample, which is no one's to set a rule on."""
    if counts is None:
        return None
    today = trader_today().isoformat()
    current = [c for c in counts if c.replaced_at is None]
    here = [c for c in current if c.rule.id in mine]
    return {
        "back": SM.hero_href(key),
        "counts": here,
        "others": len(current) - len(here),
        "verdict_at": A.VERDICT_AT,
        "just_set": request.query_params.get("rule") == RR.JUST_SET
        and any(c.rule.applies_from == today and c.rule.applies_to is None for c in counts),
    }


def _upload(sess, imp) -> list[int]:
    """The import ids of this upload, newest first: the reading he is looking at, and each
    earlier reading of the very same file, which is the same upload read again (it asks once)."""
    if imp is None:
        return []
    ids = [imp.id]
    while (before := persist.earlier_reading(sess, imp)) is not None:
        try:
            if not persist.same_file(sess, imp, before):
                break
        except persist.FileRowMissing:
            break
        ids.append(before.id)
        imp = before
    return ids


def _feedback_context(request: Request, key: str, changing: bool = False) -> dict:
    """What the question needs on a screen: where it stands on this upload, its choices, where it
    posts, and the quiet way to change an answer. `changing` asks again, for "Change". The
    sample asks nothing: a visitor leaves nothing behind, and /sample has no POST route."""
    if is_sample(request):
        return {}
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        assert trader is not None  # the screen's record was loaded for him; not on /sample
        state = FB.hero_state(sess, trader, key, _upload(sess, loader.current_import(sess, trader)))
    return {
        "feedback": state,
        "feedback_answers": FB.ANSWERS,
        "feedback_reasons": FB.REASONS,
        "feedback_url": f"{SM.hero_href(key)}/feedback",
        "feedback_change_url": f"{SM.hero_href(key)}?feedback={CHANGE}#feedback",
        "feedback_changing": changing and state.answer is not None,
    }


@router.post("/scope/hero/{key}/feedback", response_class=HTMLResponse)
def hero_feedback(
    request: Request,
    key: str,
    answer: str = Form(None),
    reason: str = Form(None),
    change: str = Form(None),
    csrf_token: str = Form(None),
):
    """One answer per screen per upload, kept against its key, then an optional reason after
    Wrong; with ``change``, a change to the latest answer on this upload.

    htmx gets the question back to swap in place; a plain form post goes back to the screen,
    where the question shows its new state.
    """
    if key not in SM.HERO:
        return HTMLResponse("", status_code=404)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        upload = _upload(sess, loader.current_import(sess, trader))
        if not upload:
            return HTMLResponse("", status_code=404)
        try:
            if answer is not None:
                FB.record_hero_answer(
                    sess,
                    trader=trader,
                    screen=key,
                    answer=answer,
                    upload=upload,
                    change=change is not None,
                )
            elif reason is not None:
                FB.record_hero_reason(sess, trader=trader, screen=key, reason=reason, upload=upload)
            else:
                return HTMLResponse("", status_code=400)
        except FB.NotAsked:
            return HTMLResponse("", status_code=400)
        sess.commit()
    if request.headers.get("HX-Request") == "true":
        return page(request, "scope/_feedback.html", **_feedback_context(request, key))
    return RedirectResponse(f"{SM.hero_href(key)}#feedback", status_code=303)
