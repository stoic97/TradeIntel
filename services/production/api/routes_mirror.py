"""The Mirror, told as the Scope: Home, four chapters, eleven facts (handoff 4, 5).

The pages format; they compute nothing. Every figure comes from
services/production/mirror/metrics.py, through scope_facts.record_context, so there is
one place each is decided and a template cannot quietly invent a number.

Every fact opens to the trades behind it, all of them. That was the long page's
drawer, and it is the cheapest trust mechanism in the product (PRD 6): a line a
trader cannot open is a claim he has to take on faith, and this product's whole
argument is that he should not have to.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, cast
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import distinct, func, select

from services.production.accounts import risk_budget as rb
from services.production.accounts.file_store import CannotDecrypt, FileStore, NoSuchFile
from services.production.api import after_clicked as AC
from services.production.api import after_closed as ACL
from services.production.api import (
    charges_line,
    day_chart,
    fact_reads,
    formatting,
    home_money,
    peak_fall,
    record_words,
    row_words,
)
from services.production.api import heroes as H
from services.production.api import home_groups as HG
from services.production.api import market_chart as MC
from services.production.api import report_filter as RF
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.api import year_view as YV
from services.production.api.routes_consent import has_diagnosis_consent, trader_today
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.charges import declared as charge_declared
from services.production.charges import record as charge_record
from services.production.charges import tie_out as TO
from services.production.charges import waterfall
from services.production.ctr.intake import outcomes, persist
from services.production.ctr.profiles import registry as profiles
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import feedback as FB
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s_enums

router = APIRouter()

SHARE_MOVED = "share"


def is_sample(request: Request) -> bool:
    """Whether this page is being drawn for /sample (routes_sample): read-only, no one's."""
    return getattr(request.state, "sample_trader_id", None) is not None


def reader(request: Request, sess):
    """Whose record a page reads: the sample's on /sample, else the signed-in trader's."""
    if is_sample(request):
        return sess.get(m.Trader, request.state.sample_trader_id)
    return current_trader(request, sess)


LOG = logging.getLogger(__name__)


def record_not_ready(request: Request, exc: Exception) -> HTMLResponse:
    """The page for a record the loader cannot read: our gap, not his error.

    It says signed words and never the exception's text, which names the quantity, date and
    lot size. For a quantity it names the instrument, from the exception's own field.
    """
    # TICKET-1103: the exception text goes to the log, not the page.
    LOG.warning("record not readable: %s", exc)
    sentence = gap = None
    if isinstance(exc, loader.MisdeclaredQuantityUnit):
        # The gap line only where the gap is ours: his quantity is in his file.
        gap = (
            record_words.QUANTITY_OUR_GAP
            if isinstance(exc, loader.LotDataFault)
            else record_words.QUANTITY_KEPT
        )
        if exc.instrument:
            # Our own lot data at fault is not his quantity.
            words = (
                record_words.LOT_SIZE_MISSING
                if isinstance(exc, loader.LotDataFault)
                else record_words.QUANTITY_NOT_LOTS
            )
            sentence = words.format(instrument=exc.instrument)
    return page(
        request,
        "mirror_no_profile.html",
        title="Your record",
        quantity_sentence=sentence,
        quantity_gap=gap,
    )


def load_record(request: Request):
    """The signed-in trader's record, or the page to show instead of it.

    Returns (response, None) when the trader must go elsewhere first - sign in,
    consent - or when there is no record to show: the instrument is not set up, or
    no trade was rebuilt (handoff 4, edge states). Otherwise (None, (trips, imp,
    context)), context being every figure the Mirror and the Scope read.
    """
    with make_session(request.app.state.engine) as sess:
        trader = reader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303), None
        if not is_sample(request) and not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303), None

        try:
            trips, imp = loader.load_for(sess, trader)
            new_days = None if is_sample(request) or imp is None else _new_days(sess, imp)
            earlier = not (is_sample(request) or imp is None) and _earlier_upload(sess, imp)
        except (profiles.UnknownInstrument, loader.MisdeclaredQuantityUnit) as exc:
            return record_not_ready(request, exc), None
        if not trips:
            return page(request, "mirror_empty.html", title="Your record"), None
        entries = waterfall.load(sess, trader, imp)  # each trade's charges, as stored (TICKET-995)
        unit = outcomes.unit_of(imp)  # what a line counts
        if is_sample(request):
            return None, (trips, imp, whole_record(sess, trader, trips, imp))
        asked = RF.decode(request.cookies.get(RF.COOKIE))
        chosen = RF.valid(asked, trips, new_days)
        request.state.report_chosen = chosen
        request.state.report_inputs = (chosen, trips, new_days, asked, earlier)
        request.state.report_filter = _report_bar(request)
        request.state.history = trips
        shown = RF.apply(trips, chosen, new_days)
        if not shown:
            return page(
                request,
                "scope/filtered_empty.html",
                title="Your record",
                imp=imp,
                report_filter=request.state.report_filter,
            ), None
        context = _with_close_bars(
            sess,
            imp,
            _with_bars(sess, imp, SF.record_context(shown, waterfall.build(entries, shown), unit)),
        )
        context["chosen_book"] = chosen.book  # the book chosen on the filter, as its chip names it
        context["chosen_period"] = chosen.period  # the period chosen on it, as its chip names it
        total = RF.printed_total(trips, chosen)
        if total is not None:
            # One book over every year prints its figure in the whole record, the one All books
            # prints for it: the dial, the headline, the row and every "whole period" line read it.
            context["share"] = replace(context["share"], total=total)
        context["record_books"] = RF.printed_rows(trips, chosen)
        return None, (shown, imp, context)


def _report_bar(request: Request, listed: dict | None = None, list_book: str | None = None) -> dict:
    """The report filter bar for this page, from what load_record chose. On a trades list,
    ``listed`` is the list's choices and the link's (trade_list.listing's ``chosen_params``) and
    ``list_book`` the book it applied: the bar names that book and comes back to the choices
    (report_filter.bar)."""
    chosen, trips, new_days, asked, earlier = request.state.report_inputs
    return RF.bar(
        chosen,
        trips,
        new_days,
        request.url.path,
        asked,
        earlier,
        listed=listed,
        list_book=list_book,
    )


def whole_record(sess, trader, trips, imp) -> dict:
    """Every figure the Mirror and the Scope read, over his whole record with no report filter:
    what /sample reads, and what the API's report answers."""
    entries = waterfall.load(sess, trader, imp)  # each trade's charges, as stored (TICKET-995)
    unit = outcomes.unit_of(imp)  # what a line counts, from the record's days
    return _with_close_bars(
        sess,
        imp,
        _with_bars(sess, imp, SF.record_context(trips, waterfall.build(entries, trips), unit)),
    )


def _with_bars(sess, imp, context: dict) -> dict:
    """The import's stored bar figures beside the record's: read, never worked out
    here, and never a bar."""
    context["bars"] = AC.load(sess, imp)
    return context


def _with_option_marks(request: Request, imp, context: dict) -> dict:
    """Each single option's place in the chain, read for "Your strikes and expiries" and its trade
    list only: it reads the import's rows and the price layer, so no other page pays
    for it."""
    from services.production.api import option_marks

    with make_session(request.app.state.engine) as sess:
        marks = option_marks.load(sess, imp, context["trips"])
    return {**context, "option_marks": marks}


def _with_close_bars(sess, imp, context: dict) -> dict:
    """The import's stored after-exit paths beside the record: read, never worked
    out here, and never a bar."""
    context["bars_after_close"] = ACL.load(sess, imp)
    return context


def _earlier_upload(sess, imp) -> bool:
    """Whether an upload came before this one, past any reading of its own file again
    (``persist.reading_before_upload``). With none, "since your last upload" has nothing to be
    since, and the page must not say his last upload added no new days."""
    return persist.reading_before_upload(sess, imp) is not None


def _new_days(sess, imp) -> set[str] | None:
    """The days the latest upload added: the day versions with no rows before them that any
    reading of this upload's file wrote, its first reading and each time it was read again (a
    reading again finds the days already there). None when there was no upload before it to be
    "since" (``persist.reading_before_upload``)."""
    before = persist.reading_before_upload(sess, imp)
    if before is None:
        return None
    readings = [
        r
        for r in sess.scalars(
            select(m.Import).where(
                m.Import.trader_id == imp.trader_id,
                m.Import.source_account == imp.source_account,
                m.Import.id > before.id,
                m.Import.id <= imp.id,
            )
        )
        if r.id == imp.id or persist.same_file(sess, imp, r)
    ]
    return set(
        sess.scalars(
            select(m.TradingDayVersion.trading_day).where(
                m.TradingDayVersion.import_id.in_([r.id for r in readings]),
                m.TradingDayVersion.rows_before == 0,
            )
        )
    )


@router.get("/mirror/filter")
def choose_filter(request: Request, period: str = RF.ALL, book: str = "", next: str = "/mirror"):
    """Remember the chosen period and book, then go back to the page it was chosen on. Only a
    report address is gone back to; anything else goes to the report's home."""
    back = (
        next
        if next.startswith(("/mirror", "/numbers", "/process", "/scope/hero/")) and "//" not in next
        else "/mirror"
    )
    response = RedirectResponse(back, status_code=303)
    chosen = RF.ReportFilter(period or RF.ALL, book or None)
    if chosen.active:
        response.set_cookie(RF.COOKIE, chosen.encode(), httponly=True, samesite="lax", path="/")
    else:
        response.delete_cookie(RF.COOKIE, path="/")
    return response


ENTER = {
    "in": "vt-in vt-tap-{tap}",
    "out": "vt-out vt-tap-{tap}",
    "lens": "vt-lens",
    "back": "vt-back",
}
"""The kit's ?enter= values and the class each puts on <html> (motion.css plays it)."""


def enter_class(request: Request) -> str:
    """The motion hook for the page, from ?enter= and ?tap=; anything else is no class."""
    enter, tap = request.query_params.get("enter"), request.query_params.get("tap", "")
    if enter not in ENTER:
        return ""
    if "{tap}" in ENTER[enter] and tap not in {str(c.number) for c in SM.CHAPTERS}:
        return ""
    return ENTER[enter].format(tap=tap)


CHAPTER_SURFACE = "scope_chapter"
"""Not one of /events' surfaces: the page can't claim a chapter was opened, only the route can."""


@router.get("/mirror", response_class=HTMLResponse)
def scope_home(request: Request):
    """Scope home (handoff 4, level 1): the four chapters on the dial, the five days'
    share in its centre. Replaces the long Mirror page; its sentences live on in the
    chapters and facts, word for word (tests/unit/mirror/test_wording_reference.py)."""
    early, record = load_record(request)
    if early is not None:
        return early
    trips, imp, context = record
    with make_session(request.app.state.engine) as sess:
        trader = reader(request, sess)
        charges = charge_record.build(sess, trader, imp)
        calculated = charge_record.calculated(sess, imp)
        charges_known = charge_record.known(sess, imp)
        # Over the trades shown, so the line and the figure before charges go with the headline.
        calc = charges_line.of(sess, imp, trips) or charges_line.total_only(sess, imp)
        declared = rb.in_force(rb.for_trader(sess, trader), trader_today().isoformat())
        number = rb.rupees(declared)
    history = getattr(request.state, "history", None) or trips
    context["printed_history"] = formatting.printed_record(history)  # every book as printed
    home = SF.home_context(
        context,
        imp,
        _opened_chapters(request),
        number=number,
        read=_fact_reads(request, imp),
        calculated=charges_known,
    )
    # The dial by group, each wedge its hero screen's aha, and the card under it (home_groups).
    items = hero_groups(request, trips, imp, context)
    gross_only = not (imp.fees_available or charges_known)
    home["view"] = HG.view(items, context["share"].total, gross=gross_only)
    starts = HG.start_here(items)
    if starts and starts.get("pt_sides"):
        # The part Start here names is the Total of the list its lower side opens.
        starts = {**starts, "part": _list_total(request, imp, context, starts["pt_sides"][0].href)}
    return page(
        request,
        "scope/home.html",
        title="Scope",
        enter_class=enter_class(request),
        imp=imp,
        trade_count=len(trips),
        trading_day_count=context["file_trading_days"],
        charges=charges,
        calculated=calculated,
        calc=calc,
        # His year in review, from the facts index; never on the sample.
        year_link=None if is_sample(request) else max(YV.years(history), default=None),
        # Every year he traded, oldest first: with more than one, each its own review
        # (rikk, 25 Dec 2026).
        year_links=[] if is_sample(request) else YV.years(history),
        start_here=starts,
        # Where the money went: the result taken apart on one scale (home_money).
        money_beat=home_money.beat(trips, context, context["charges"], gross_only),
        missing_fields=SM.fields_missing(trips),  # TICKET-1464: one fix line per field it lacks
        rules_home=_rules_home(request, history, imp),
        **home,
    )


TRADES_PATH = re.compile(r"/mirror/fact/([a-z0-9-]+)/trades")


def _list_total(request: Request, imp, context: dict, href: str | None) -> Decimal | None:
    """The Total line of the trade list ``href`` opens (trade_list.listing's ``net_total``), so
    a figure that names a list's trades says what that list totals to."""
    if not href:
        return None
    url = urlsplit(href)
    match = TRADES_PATH.fullmatch(url.path)
    if not match:
        return None
    with make_session(request.app.state.engine) as sess:
        expiries = loader.expiries_for(sess, imp)
    query = dict(parse_qsl(url.query))
    return TL.listing(match.group(1), context, query, expiries)["net_total"]


def _rules_home(request: Request, trips, imp) -> dict | None:
    """The Start here card's line on his rules (routes_rules.home_line), over his whole record;
    none on the sample, which is no one's rules."""
    if is_sample(request):
        return None
    from services.production.api import routes_rules

    with make_session(request.app.state.engine) as sess:
        trader = sess.get(m.Trader, imp.trader_id)
        return routes_rules.home_line(sess, trader, trips, imp)


def hero_groups(request: Request, trips, imp, context: dict) -> list[dict]:
    """Home's four groups on the record a hero screen reads (routes_hero: the same trades, the
    same filter, the same earlier reading), so each wedge is that screen's own aha."""
    from services.production.api import routes_hero  # it reads this module's record

    with make_session(request.app.state.engine) as sess:
        expiries = loader.expiries_for(sess, imp)
        earlier = routes_hero._earlier(sess, request, imp)
    return HG.groups(H.Record(trips, imp, context, expiries), earlier)


def start_here(request: Request) -> dict | None:
    """The "Start here" card for the signed-in home (/): the one Scope home shows, read on the
    record its hero screen reads. None where Scope home would show something else instead."""
    early, record = load_record(request)
    request.state.report_filter = None  # "/" draws no report filter bar
    if early is not None or record is None:
        return None
    trips, imp, context = record
    return HG.start_here(hero_groups(request, trips, imp, context))


@router.get("/mirror/chapter/{n}", response_class=HTMLResponse)
def scope_chapter(request: Request, n: int):
    """A chapter: the dial re-divided into its facts, a story card for each."""
    try:
        chapter = SM.chapter(n)
    except KeyError:
        raise HTTPException(
            status_code=404
        ) from None  # the Not found page, with its way Home (TICKET-860)
    early, record = load_record(request)
    if early is not None:
        return early
    _trips, imp, context = record
    if not is_sample(request):  # a visitor to /sample leaves nothing behind
        _mark_opened(request, chapter)
    figs = SF.facts(context, imp)
    return page(
        request,
        "scope/chapter.html",
        title=chapter.name,
        enter_class=enter_class(request),
        chapter=chapter,
        view=SF.chapter_view(n, figs, read=_fact_reads(request, imp)),
        facts=figs,
        imp=imp,
        # the "What we could not read" card counts "Rows set aside" as its page does
        set_aside=(
            _set_aside(request, imp) if any(f.key == "unread" for f in chapter.facts) else None
        ),
        next_step=SM.chapter_step(n, len(context["worst_days"].days)),
        # The hero screens this chapter opens, one tap each (the founder's ruling of 17 Dec 2026).
        heroes=[{"href": SM.hero_href(h.key), "title": h.title} for h in SM.heroes_in(n)],
        sources=s_enums.RiskUnitSourceV1,
        **_feedback_context(request, n),
        **context,
    )


def _opened_chapters(request: Request) -> frozenset[int]:
    """The chapters this trader has opened, whichever upload he was reading."""
    if is_sample(request):
        return frozenset()
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        assert (
            trader is not None
        )  # a record was loaded for him (load_record), and /sample returned above
        keys = set(
            sess.scalars(
                select(m.DwellEvent.key).where(
                    m.DwellEvent.trader_id == trader.id, m.DwellEvent.surface == CHAPTER_SURFACE
                )
            )
        )
    return frozenset(c.number for c in SM.CHAPTERS if c.name in keys)


def read_pages(sess, trader) -> frozenset[str]:
    """The report pages this trader has read: each one's dwell "view" (TICKET-903)."""
    keys = sess.scalars(
        select(m.DwellEvent.key).where(
            m.DwellEvent.trader_id == trader.id,
            m.DwellEvent.surface == "mirror_line",
            m.DwellEvent.event == "view",
        )
    )
    return SM.read_from(keys)


def _read_pages(request: Request) -> frozenset[str]:
    if is_sample(request):
        return frozenset()
    with make_session(request.app.state.engine) as sess:
        return read_pages(sess, current_trader(request, sess))


def _fact_reads(request: Request, imp) -> frozenset[str]:
    """The pages he has opened in this upload (fact_reads); the sample has read nothing."""
    if is_sample(request):
        return frozenset()
    with make_session(request.app.state.engine) as sess:
        return fact_reads.opened(sess, current_trader(request, sess), imp)


def _note_fact_read(request: Request, imp, key: str) -> None:
    """Noted when the page is served, so "opened" doesn't depend on a script running."""
    if is_sample(request):
        return
    chosen = getattr(request.state, "report_chosen", None)
    with make_session(request.app.state.engine) as sess:
        fact_reads.record(
            sess,
            current_trader(request, sess),
            imp,
            key,
            chosen.period if chosen else RF.ALL,
            chosen.book if chosen else None,
        )


def _mark_opened(request: Request, chapter: SM.Chapter) -> None:
    """Noted on the server, so "read" doesn't depend on a script running. One row a chapter;
    the key is its name, because an event's key never holds a digit (routes_events)."""
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        assert trader is not None  # a record was loaded for him (load_record); not on /sample
        seen = sess.scalar(
            select(m.DwellEvent.id)
            .where(
                m.DwellEvent.trader_id == trader.id,
                m.DwellEvent.surface == CHAPTER_SURFACE,
                m.DwellEvent.key == chapter.name,
            )
            .limit(1)
        )
        if seen is None:
            sess.add(
                m.DwellEvent(
                    trader_id=trader.id,
                    surface=CHAPTER_SURFACE,
                    key=chapter.name,
                    event="view",
                    at=datetime.now(UTC),
                    duration_ms=None,
                )
            )
            sess.commit()


def _feedback_context(request: Request, n: int) -> dict:
    """What the feedback row needs: where it stands, its choices, where it posts."""
    if n not in FB.CHAPTERS or is_sample(request):
        return {}
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        assert trader is not None  # the chapter's record was loaded for him; /sample returned above
        state = FB.state(sess, trader, n)
    return {
        "feedback": state,
        "feedback_answers": FB.ANSWERS,
        "feedback_reasons": FB.REASONS,
        "feedback_url": f"/mirror/chapter/{n}/feedback",
    }


@router.post("/mirror/chapter/{n}/feedback", response_class=HTMLResponse)
def chapter_feedback(
    request: Request,
    n: int,
    answer: str = Form(None),
    reason: str = Form(None),
    csrf_token: str = Form(None),
):
    """B4: one answer per chapter (1-3), then an optional reason after Wrong.

    htmx gets the feedback row back to swap in place; a plain form post goes back
    to the chapter, where the row shows its new state.
    """
    if n not in FB.CHAPTERS:
        return HTMLResponse("", status_code=404)
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        imp = loader.current_import(sess, trader)
        if imp is None:
            return HTMLResponse("", status_code=404)
        try:
            if answer is not None:
                FB.record_answer(sess, trader=trader, chapter=n, answer=answer, import_id=imp.id)
            elif reason is not None:
                FB.record_reason(sess, trader=trader, chapter=n, reason=reason)
            else:
                return HTMLResponse("", status_code=400)
        except FB.NotAsked:
            return HTMLResponse("", status_code=400)
        sess.commit()
    if request.headers.get("HX-Request") == "true":
        return page(request, "scope/_feedback.html", **_feedback_context(request, n))
    return RedirectResponse(f"{SM.chapter_href(n)}#feedback", status_code=303)


def _moved(request: Request, key: str, rest: str = "") -> RedirectResponse:
    """A fact that merged into another: same page below it, same query. No record is read,
    so the page it lands on is the one that asks for a login."""
    query = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(f"/mirror/fact/{SM.MOVED_FACTS[key]}{rest}{query}", status_code=301)


@router.get("/mirror/fact/{key}", response_class=HTMLResponse)
def scope_fact(request: Request, key: str):
    """A fact (handoff 4, level 3): the lens and path, the Mirror's sentences and
    figures, then every trade behind it."""
    if key in SM.MOVED_FACTS:
        return _moved(request, key)
    if key == SHARE_MOVED:  # it was fact 2 of chapter 1; its one new row is on worst days now
        return RedirectResponse(SM.fact_href("worst-days", lens=False), status_code=303)
    if key not in SM.FACTS:
        raise HTTPException(status_code=404)  # the Not found page, with its way Home (TICKET-860)
    early, record = load_record(request)
    if early is not None:
        return early
    _trips, imp, context = record
    if key == "strikes":
        context = _with_option_marks(request, imp, context)
    chapter, index = SM.chapter_of(key)
    _note_fact_read(request, imp, key)
    unread = _unread(request, imp) if key == "unread" else {}
    figs = SF.facts(context, imp)
    if key == "after" and request.query_params.get("u"):  # the chip he picked
        figs["after"].update(SF.after_page(context, request.query_params["u"]))
    if key == "after-close" and request.query_params.get("u"):  # the chip he picked
        figs["after-close"].update(SF.after_close_page(context, request.query_params["u"]))
    if key == "run" and request.query_params.get("run") == "costliest":  # his choice of run, a link
        figs["run"]["first"] = "costliest"
    ending: dict[str, Any] = (
        {"ending": _ending(request, imp, figs[key])} if key == "not-told" else {}
    )
    flagged: dict[str, Any] = (
        {"flagged_days": _flagged_days(request, imp)} if key == "worst-days" else {}
    )
    tied: dict[str, Any] = _tie_out(request, imp) if key == "charges" else {}
    held_before = _held_before(request, imp) if key == "held" else 0
    journals = _journal_links(request, key, figs[key], context)
    counted_days = len(context["worst_days"].days)  # the count the worst-days words are from
    fact = SM.named(key, counted_days)
    return page(
        request,
        f"scope/facts/{key}.html",
        title=fact.title,
        enter_class=enter_class(request),
        body_class="screen__body--fact",
        chapter=chapter,
        index=index,
        number=index + 1,
        fact=fact,
        back_href=SM.chapter_href(chapter.number, fact=index + 1),
        spine=SM.spine(key, _read_pages(request), counted_days),
        tour=SM.tour(key, counted_days),
        answers=SF.short_answers(figs),
        f=figs[key],
        # TICKET-1464: the field its state names, for the page's one fix line (routes_identity)
        missing_fields=SM.fields_of(key) if figs[key]["missing"] else frozenset(),
        facts=figs,
        # chapter 2's card asks for the small books' fold open (scope/cards/math.html)
        books_open=request.query_params.get("books") == "open",
        groups=[] if figs[key]["see_all"] else SM.groups(key, context),
        imp=imp,
        sources=s_enums.RiskUnitSourceV1,
        **unread,
        **ending,
        **flagged,
        **tied,
        **journals,
        **context,
        held_before=held_before,
    )


def _held_before(request: Request, imp) -> int:
    """The shares his record sold with no buy before them in the file: held before it starts."""
    if imp is None or is_sample(request):
        return 0
    with make_session(request.app.state.engine) as sess:
        return persist.held_before_file(sess, imp)


def _tie_out(request: Request, imp) -> dict[str, Any]:
    """The charges page's tie-out: his broker's file's own charges beside the rate table's,
    where his record was read from a file that states them; else whether Scope's charges came
    from the rate table. Nothing for the sample."""
    if is_sample(request) or imp is None:
        return {"tie_out": None, "from_rates": False}
    reader = TO.reader_for(imp.adapter_id)
    with make_session(request.app.state.engine) as sess:
        record = sess.get(m.Import, imp.id)
        trader = sess.get(m.Trader, imp.trader_id)
        if record is None or trader is None:
            return {"tie_out": None, "from_rates": False}
        if reader is None:
            return {"tie_out": None, "from_rates": charge_record.calculated(sess, record)}
        settings = request.app.state.settings
        store = FileStore(root=settings.file_store, key=settings.file_key)
        stated: dict[str, Decimal] = {}
        for raw in persist.files_read(sess, record):
            try:
                content = store.get(raw.sha256)
            except (NoSuchFile, CannotDecrypt):
                return {"tie_out": None, "from_rates": False}
            got = TO.stated(imp.adapter_id, content, raw_hash=raw.sha256) or {}
            for k, v in got.items():
                stated[k] = stated.get(k, Decimal(0)) + v
        trips = list(sess.scalars(select(m.Trip).where(m.Trip.import_id == record.id)))
        declared = charge_declared.figures(sess, trader).get(reader.broker)
        ours = TO.ours(trips, reader.broker, declared.per_order if declared else None)
    return {
        "tie_out": {"broker": reader.broker_name, "rows": TO.tie_out(stated, ours)},
        "from_rates": False,
    }


def _flagged_days(request: Request, imp) -> set[str]:
    if is_sample(request):
        return set()
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        assert (
            trader is not None
        )  # a record was loaded for him (load_record), and /sample returned above
        return FB.flagged_days(sess, trader, imp.id)


def _journal_ids(sess, trader, days: set[str]) -> dict[str, int]:
    """The newest DAY journal for each of `days`. Ascending version_no, so the latest version
    of a day is the one left in the map; a day with no journal is not in it."""
    if not days:
        return {}
    return dict(
        sess.execute(
            select(m.Journal.period_start, m.Journal.id)
            .where(
                m.Journal.trader_id == trader.id,
                m.Journal.unit == s_enums.JournalUnit.DAY,
                m.Journal.period_start.in_(sorted(days)),
            )
            .order_by(m.Journal.version_no)
        ).all()
    )


def _look_back(request: Request, iso: str) -> dict | None:
    """His current day Journal for `iso` and how many of its taps are still to answer, or None
    when there is none (signed out, no consent, or no day Journal for the date)."""
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None or not has_diagnosis_consent(sess, trader):
            return None
        journal = next(
            (
                j
                for j in gen.newest_first(sess, trader=trader)
                if j.unit == s_enums.JournalUnit.DAY and j.period_start == iso
            ),
            None,
        )
        if journal is None:
            return None
        left = _taps_left(request, sess, trader, journal)
        return None if left is None else {"href": f"/journals/{journal.id}", "taps": left}


def _taps_left(request: Request, sess, trader: m.Trader, journal: m.Journal) -> int | None:
    """How many of a day Journal's taps are still to answer (0: he has looked back at it), read
    without writing; None when they can't be read, and the caller shows what it showed before."""
    from services.production.api import journal_day

    try:
        return journal_day.taps_left(request, sess, trader, journal)
    except Exception as failed:  # noqa: BLE001 - a page never fails for this count
        LOG.warning(
            "journal %s: its taps could not be read (%s)", journal.id, type(failed).__name__
        )
        return None
    finally:
        sess.rollback()  # read only: nothing it read may be written


def _journal_links(request: Request, key: str, fact: dict, context: dict) -> dict:
    """A finding links the journal of the day it is about, or shows no link (TICKET-839), and
    the link says which page opened it, so the Journal offers the way back (TICKET-903).
    Worst days: one href per block whose day has a journal. The run: the day it began. The
    busiest day: that day."""
    if is_sample(request):  # its Journals are no visitor's to open
        return {}
    busiest = str(context["days"].busiest_day) if context["days"].busiest_day else None
    if key == "worst-days":
        days = {b["iso"] for b in fact["blocks"]}
    elif key == "run" and context["run"].days:
        days = {context["run"].days[0]}
    elif key == "busiest" and busiest:
        days = {busiest}
    else:
        return {}
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        opens = _journal_ids(sess, trader, days)
        # The losing-run and worst-days pages open the day at its moment (TICKET-1150), once
        # he has looked back at it: before that the Journal day asks its taps first and hides
        # the day's trades, so the link opens Scope's day page, every trade on it and a button
        # to the taps (a figure opens its evidence). The busiest day's link is about that
        # day's questions and stays as it is.
        hrefs = {}
        for day, jid in opens.items():
            if key == "busiest":
                hrefs[day] = f"/journals/{jid}?from={key}"
                continue
            journal = sess.get(m.Journal, jid)
            left = (
                None
                if journal is None or trader is None
                else _taps_left(request, sess, trader, journal)
            )
            hrefs[day] = (
                f"/journals/{jid}?from={key}#the-moment" if left == 0 else f"/mirror/day/{day}"
            )
    if key == "worst-days":
        return {"journal_hrefs": hrefs}
    if key == "busiest":
        return {"busiest_journal_href": hrefs.get(cast(str, busiest))}  # "busiest" needs one, above
    return {"run_journal_href": hrefs.get(context["run"].days[0])}


def _ending(request: Request, imp, fact: dict) -> dict:
    """What the report's last page reads from beyond the record (TICKET-825)."""
    with make_session(request.app.state.engine) as sess:
        trader = reader(request, sess)
        worst = fact["flagged"]["worst"]
        opens = {} if worst is None else _journal_ids(sess, trader, {worst["iso"]})
        sample = is_sample(request)  # a visitor has no Journal: no link to one
        earlier = sess.scalars(
            select(m.Import)
            .join(m.Trip, m.Trip.import_id == m.Import.id)
            .where(m.Import.trader_id == trader.id, m.Import.id < imp.id)
            .order_by(m.Import.id.desc())
            .limit(1)
        ).first()
        return {
            "journal_href": None
            if sample
            else (
                f"/journals/{opens[worst['iso']]}?from=not-told"
                if worst and worst["iso"] in opens
                else "/journals"
            ),
            "changed": earlier
            and {
                "trades": (imp.trips_reconstructed, earlier.trips_reconstructed),
                "days": (_trading_days(sess, imp.id), _trading_days(sess, earlier.id)),
                # One file read again is not a new file (TICKET-844).
                "same_file": persist.same_file(sess, imp, earlier),
            },
            "answered": FB.report_answer(sess, trader, imp.id) is not None,
            "answers": FB.ANSWERS,
        }


def _trading_days(sess, import_id: int) -> int:
    return sess.scalar(
        select(func.count(distinct(m.Trip.trading_day))).where(m.Trip.import_id == import_id)
    )


@router.post("/mirror/feedback", response_class=HTMLResponse)
def report_feedback(
    request: Request, answer: str = Form(None), note: str = Form(None), csrf_token: str = Form(None)
):
    """The whole report: one answer, a tap, on the report's last page. A typed note is refused
    (rikk, 1 Dec 2026: the trader's input is a tap, never typed text); notes kept before stay."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    if (note or "").strip():
        return HTMLResponse("", status_code=400)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        imp = loader.current_import(sess, trader)
        if imp is None:
            return HTMLResponse("", status_code=404)
        try:
            FB.record_report_answer(
                sess, trader=trader, import_id=imp.id, answer=answer or "", note=None
            )
        except FB.NotAsked:
            return HTMLResponse("", status_code=400)
        sess.commit()
    return RedirectResponse(f"{SM.fact_href('not-told', lens=False)}#report-check", status_code=303)


@router.post("/mirror/feedback/day", response_class=HTMLResponse)
def day_feedback(
    request: Request,
    trading_day: str = Form(None),
    note: str = Form(None),
    csrf_token: str = Form(None),
):
    """ "Is this day wrong?" on one of the five worst days, which it must be: one tap. A typed note
    is refused, as on the report's own check."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    if (note or "").strip():
        return HTMLResponse("", status_code=400)
    early, record = load_record(request)
    if early is not None:
        return early
    _trips, imp, context = record
    if trading_day not in {b.trading_day for b in context["day_blocks"]}:
        return HTMLResponse("", status_code=400)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        assert trader is not None  # load_record above found his record
        FB.flag_day(
            sess,
            trader=trader,
            import_id=imp.id,
            trading_day=trading_day,
            note=None,
        )
        sess.commit()
    return RedirectResponse(
        f"{SM.fact_href('worst-days', lens=False)}#day-{trading_day}", status_code=303
    )


DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
YEAR = re.compile(r"\d{4}")


def _his_rules(sess, trader) -> list:
    """The rules he set, for rule adherence (``rules.rule_adherence``)."""
    from services.production.api.routes_rules import _rules

    return _rules(sess, trader)


@router.get("/year/{year}", response_class=HTMLResponse)
def year_in_review(request: Request, year: str):
    """His year in review: his own trades in one calendar year, every line opening
    them. Behind sign-in; no share button, no image export, no public address."""
    if not YEAR.fullmatch(year):
        raise HTTPException(status_code=404)
    chosen = int(year)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        trips, imp = loader.load_for(sess, trader)
        mine = YV.of_year(trips, chosen)
        if not mine:
            raise HTTPException(status_code=404)
        wf = waterfall.build(waterfall.load(sess, trader, imp), mine)
        charges = wf.before - wf.after if wf.steps else None
        rules = _his_rules(sess, trader)
    review = YV.build(trips, chosen, charges=charges, rules=rules)
    hrefs = {
        "all": YV.list_href(chosen),
        # The months line counts same-day trades only, so it opens those.
        "months": YV.list_href(chosen, same_day="yes"),
        "charges": YV.charges_href(chosen),
        "high": YV.list_href(chosen, month=review.high.key) if review.high else None,
        "low": YV.list_href(chosen, month=review.low.key) if review.low else None,
        "only": YV.list_href(chosen, month=review.only.key) if review.only else None,
        "hour": YV.list_href(chosen, hour=review.busiest.hour) if review.busiest else None,
    }
    return page(
        request,
        "year.html",
        title=YV.TITLE.format(year=chosen),
        imp=imp,
        review=review,
        labels=YV.LABELS,
        hrefs=hrefs,
        high_month=YV.month_label(review.high.key) if review.high else None,
        low_month=YV.month_label(review.low.key) if review.low else None,
        only_month=YV.month_label(review.only.key) if review.only else None,
        busiest_hour=YV.hour_label(review.busiest.hour) if review.busiest else None,
        not_back=YV.NOT_BACK,
        no_fall=YV.NO_FALL,
        not_enough=YV.NOT_ENOUGH,
    )


@router.get("/mirror/day/{iso}", response_class=HTMLResponse)
def trading_day(request: Request, iso: str):
    """One trading day: every trade opened that day, and its journal (TICKET-905). Any date the
    report writes opens here. A day his record doesn't hold is not found."""
    if not DAY.fullmatch(iso):
        raise HTTPException(status_code=404)
    # One page for a day: a day he has looked back at (every tap answered) opens its Journal
    # day, which then reads straight as its story. Any other day stays here, every trade and
    # figure shown (a figure opens its evidence), with a button to the taps still to answer.
    # A filtered view (any query string) never moves, and the sample never looks.
    look_back = None if is_sample(request) else _look_back(request, iso)
    if look_back is not None and look_back["taps"] == 0 and not request.url.query:
        return RedirectResponse(look_back["href"], status_code=303)
    early, record = load_record(request)
    if early is not None:
        return early
    trips, imp, context = record
    that_day = [t for t in trips if t.trading_day == iso]
    if not that_day:
        raise HTTPException(status_code=404)
    with make_session(request.app.state.engine) as sess:
        # The sample's Journals are no visitor's to open, so its day page has no link to one.
        opens = {} if is_sample(request) else _journal_ids(sess, reader(request, sess), {iso})
        legs: dict[str, tuple[str | None, str | None]] = {}
        figures: dict = {}
        if imp is not None:
            # Which instrument each trade was, and the bar figures stored for it.
            for trip_id, position_id, exchange, symbol in sess.execute(
                select(m.Trip.trip_id, m.Trip.position_id, m.Trip.exchange, m.Trip.symbol).where(
                    m.Trip.import_id == imp.id
                )
            ):
                legs.setdefault(position_id or trip_id, (exchange, symbol))
            figures = {
                f.trip_id: f
                for f in sess.scalars(
                    select(m.BarTradeFigure).where(m.BarTradeFigure.import_id == imp.id)
                )
            }
    # The day's prices are drawn with each trade where it was opened and closed, so a trade
    # with no times (a day-level file, definitions_v1.md) is left off it.
    timed = [t for t in trips if mx.has_times(t)]
    chart = (
        MC.build(
            MC.prices(),
            date.fromisoformat(iso),
            timed,
            legs,
            figures,
            request.query_params.get("u"),
            SM.printed(context),
        )
        if day_chart.drawable(that_day)
        else None
    )
    before, after = mx.day_neighbours(trips, iso)
    return page(
        request,
        "scope/day.html",
        title=formatting.day(iso),
        imp=imp,
        when=formatting.day(iso),
        count=len(that_day),
        groups=SM.groups("busiest", context, only=that_day),
        chart=chart,
        journal_href=f"/journals/{opens[iso]}" if iso in opens else None,
        look_back=look_back if look_back and look_back["taps"] else None,
        path=day_chart.view(mx.day_path(that_day)) if day_chart.drawable(that_day) else None,
        no_times=bool(that_day) and not day_chart.drawable(that_day),
        # What Your numbers gives this day: its same-day trades.
        same_day_net=sum((t.net for t in that_day if t.closed_same_day), Decimal(0))
        if any(t.closed_same_day for t in that_day)
        else None,
        before=(before, formatting.day(before)) if before else None,
        after=(after, formatting.day(after)) if after else None,
    )


@router.get("/mirror/fact/{key}/trades", response_class=HTMLResponse)
def scope_fact_trades(request: Request, key: str):
    """Every trade behind a fact, with the filters the fact page has no room for. A fact
    page links here when its list is long (TICKET-822), so nothing behind it is out of reach."""
    if key in SM.MOVED_FACTS:
        return _moved(request, key, "/trades")
    if key not in TL.FACTS_WITH_TRADES:
        raise HTTPException(status_code=404)  # the Not found page, with its way Home (TICKET-860)
    early, record = load_record(request)
    if early is not None:
        return early
    _trips, imp, context = record
    if key == "strikes":
        context = _with_option_marks(request, imp, context)
    with make_session(request.app.state.engine) as sess:
        expiries = loader.expiries_for(sess, imp)
        if key == "risk" and request.query_params.get("rules") in TL.RULE_FIGURES:
            from services.production.api import routes_rules

            # Counted over the whole record, as the rules page counts them, never the filtered part.
            whole = getattr(request.state, "history", context["trips"])
            mine = sess.get(m.Trader, imp.trader_id)
            context = {
                **context,
                "rule_members": {
                    "governed": routes_rules.adherence_of(sess, mine, whole).governed_ids
                },
            }
        if key == "risk" and request.query_params.get("line"):
            from services.production.api import process_bars

            context = {
                **context,
                "stored_bars": process_bars.stored(sess, imp.id),
                "stored_ranges": process_bars.ranges(sess, imp.id),
            }
    if key == TL.EVERY_TRADE:
        # Every book as Scope home prints it, so a book's list totals to its row (books_chart).
        history = getattr(request.state, "history", None) or context["trips"]
        context = {**context, "printed_history": formatting.printed_record(history)}
    chapter, index = SM.chapter_of(key)
    fact = SM.named(key, len(context["worst_days"].days))
    listing = TL.listing(
        key,
        context,
        request.query_params,
        expiries,
        history=getattr(request.state, "history", None),
    )
    # The bar above names the book the list's own Book dropdown shows, so the two never differ.
    if not is_sample(request):  # the sample is never filtered and draws no bar
        request.state.report_filter = _report_bar(
            request, listing["chosen_params"], listing["book"]
        )
    # No filter and no trade: the page says why, in the fact's own state words.
    why = (
        None
        if listing["shown"] or listing["filtered"]
        else TL.none_why(key, SF.facts(context, imp)[key])
    )
    title, fact_href, head = f"{fact.title}: see all trades", SM.fact_href(key, lens=False), None
    if listing["fall"] is not None:
        # The trades in his max drawdown, opened from "Where the money came from": named for the
        # fall, with its dates, and the path leads back to the money page, not to this list's fact.
        head = peak_fall.list_head(listing["fall"], context["trips"], SM.printed(context))
        chapter, index = SM.chapter_of(peak_fall.FACT)
        fact = SM.named(peak_fall.FACT, len(context["worst_days"].days))
        title, fact_href = head["title"], SM.fact_href(peak_fall.FACT, lens=False)
    return page(
        request,
        "scope/trades.html",
        title=title,
        body_class="screen__body--fact",
        chapter=chapter,
        index=index,
        fact=fact,
        fact_href=fact_href,
        head=head,
        imp=imp,
        listing=listing,
        none_why=why,
    )


CONFIRMED_ROW = "You told us this row repeats a trade already in the file."


def _plain_refusal(reason: str) -> str:
    """Why a stored trade was refused, for a trader. New uploads refuse no sold option."""
    if "short option" in reason:
        return "A sold option. Scope did not count these when this file was read."
    return "Scope could not count this trade when this file was read."


def _set_aside(request: Request, imp) -> persist.SetAside:
    """The card's "Rows set aside", counted as the import check counts it."""
    with make_session(request.app.state.engine) as sess:
        return persist.set_aside(sess, imp)


def _unread(request: Request, imp) -> dict:
    """The rows behind "What we could not read": every row set aside or not read,
    each with its reason, and every trade refused - as the import review lists them."""
    with make_session(request.app.state.engine) as sess:
        rows = sess.scalars(
            select(m.ImportRow)
            .where(
                m.ImportRow.import_id == imp.id, m.ImportRow.status.in_(("EXCLUDED", "REJECTED"))
            )
            .order_by(m.ImportRow.row_no)
        ).all()
        refused = sess.scalars(
            select(m.SkippedTrip)
            .where(m.SkippedTrip.import_id == imp.id)
            .order_by(m.SkippedTrip.id)
        ).all()
        own_rows, repeat_rows = persist.excluded_by_kind(
            [(r.row_no, r.reason or CONFIRMED_ROW) for r in rows if r.status == "EXCLUDED"]
        )
        return {
            # Listed by kind, each under the name the table gives it.
            "own_rows": own_rows,
            "repeat_rows": repeat_rows,
            "rejected": [
                (r.row_no, row_words.plain(r.reason)) for r in rows if r.status == "REJECTED"
            ],
            "refused": [_plain_refusal(t.reason) for t in refused],
            # "Rows set aside" counts what the import check counts, by kind.
            "set_aside": persist.count_set_aside(rows),
        }
