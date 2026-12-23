"""The Journal screens (PRD 7).

Three things here are deliberate and would each be easy to get wrong.

**Five on the surface.** An upload that backfills a year generates every Journal and
shows five: the days the report has already named (``days_worth_a_look``), or the latest
five if it can't name any, with the rest behind a catch-up link. The PRD says a developer
who renders sixty entries has built a defect, so the surface is a function
(``generate.surface``) rather than a slice written at the template.

**Opened is recorded before the question is asked.** The willingness-to-pay trigger
counts Journals opened, and the Journal being read right now is one of them -- so
``mark_opened`` runs before ``ask_here``, which is what makes the third opened
Journal the one that asks.

**No clock times on this page.** The trades are labelled by their order in the
period, not by time of day. Trip rows carry the timestamps as stored; converting
them to the instrument's zone is the Mirror loader's job, and a second copy of that
conversion here is a second place for it to be wrong. It was wrong once already --
every Mirror time rendered in UTC, so a 09:20 trade read as 03:50. The prose carries
the day's shape; the prompts only need to say which trade.
"""

from __future__ import annotations

import json
from datetime import timedelta, timezone
from decimal import Decimal
from typing import cast
from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import or_, select

from services.production import demo
from services.production.api import after_clicked as AC
from services.production.api import asking, charges_words, day_chart, formatting
from services.production.api import before_clicked as BC
from services.production.api import days_worth_a_look as worth
from services.production.api import market_chart as MC
from services.production.api import relive as RL
from services.production.api import scope_map as SM
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.charges import record as charge_record
from services.production.ctr.adapters import units
from services.production.ctr.intake import outcomes, persist
from services.production.ctr.profiles import registry as profiles
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import (
    day_answers,
    day_questions,
    day_timing,
    decisions,
    fields,
    leaving,
    moment,
    month_view,
    prose,
    recency,
    remember,
    taps,
    wtp,
)
from services.production.journal import generate as gen
from services.production.journal import sections as sec
from services.production.mirror import feedback, loader
from services.production.mirror import metrics as mx

router = APIRouter()

WRITTEN_BEFORE = (
    ("planned_sl", "Where was your stop?"),
    ("rationale", "What was the trade?"),
    ("stop_existed_at_entry", "Was the stop on the chart when you entered?"),
)
"""The typed questions a trade card asked before the taps-only rule. Never asked again: what he
typed
shows read-only, under "Written before", and the field route refuses a new typed answer."""

CHOICE_PROMPTS = {name: (fields.QUESTIONS[name], fields.CHOICES[name]) for name in fields.CHOICES}
"""Every fixed trade question, each answered by one tap: a chip is a submit button. A day asks
three of them at most (journal/taps.py)."""

ANSWERED_ON_A_CARD = tuple(name for name, _ in WRITTEN_BEFORE) + tuple(fields.CHOICES)


def _card(asked: list[str], given: dict) -> dict:
    """What one trade card shows: the questions it asks, the taps he gave to questions it no
    longer asks, and what he typed before."""
    said = []
    for name in fields.CHOICES:
        row = given[name]
        if name not in asked and row is not None:
            said.append(
                (fields.QUESTIONS[name], dict(fields.CHOICES[name]).get(row.value, row.value))
            )
    before = [
        (question, given[name].value)
        for name, question in WRITTEN_BEFORE
        if given[name] is not None and (given[name].value or "").strip()
    ]
    return {"asks": asked, "said": said, "before": before}


def _gate(request: Request, sess):
    """The trader, or the response that sends him somewhere else first."""
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


def _owned(sess, trader: m.Trader, journal_id: int) -> m.Journal:
    """A Journal of another trader's is not found, not forbidden.

    Answering 403 would confirm the id exists and belongs to someone.
    """
    journal = sess.get(m.Journal, journal_id)
    if journal is None or journal.trader_id != trader.id:
        raise HTTPException(status_code=404)
    return journal


def trips_of(sess, trader: m.Trader, journal: m.Journal) -> list[m.Trip]:
    """The trips this Journal covers, in the order they were opened.

    Read from the upload that wrote this Journal, not the current one: a Journal written
    from the first upload keeps its trades after the second lands. And not from every
    upload: trip_id is a content hash, so the same trade in a later upload has the same
    id and would be listed once per upload (TICKET-796).
    """
    ids = json.loads(journal.trip_ids)
    if not ids:
        return []
    found = sess.scalars(
        select(m.Trip)
        .join(m.Import, m.Trip.import_id == m.Import.id)
        .where(
            m.Import.trader_id == trader.id,
            m.Trip.import_id == journal.import_id,
            or_(m.Trip.trip_id.in_(ids), m.Trip.position_id.in_(ids)),
        )
    ).all()
    return sorted(found, key=lambda t: t.entry_ts)


def trades_of(rows: list[m.Trip]) -> list[dict]:
    """Those rows as a trader reads them: a position's legs are one trade, added up."""
    trades: dict[object, dict] = {}
    for row in rows:
        key = (row.import_id, row.position_id) if row.position_id else row.id
        trade = trades.setdefault(
            key,
            {"trip_id": row.position_id or row.trip_id, "net": Decimal(0), "symbol": row.symbol},
        )
        trade["net"] += row.net
    return list(trades.values())


def _record(sess, trader: m.Trader, imp: m.Import | None = None) -> list[mx.Trip]:
    """His trades as the report reads them. Without a profile they can't be read: no flags.

    The current upload's, unless one is named: a Journal written from an earlier upload
    still reads its trades from that one."""
    try:
        return loader.load_for(sess, trader, imp)[0]
    except profiles.UnknownInstrument:
        return []


def _unit(sess, trader: m.Trader) -> units.Unit:
    """What his record's lines count (ctr.adapters.units), decided by the reader that read it."""
    imp = demo.current_import(sess, trader)
    return outcomes.unit_of(imp)


def _flags_on(journal: m.Journal, flags: dict) -> list[worth.Flag]:
    """A flag is about a day, so a Journal covering longer has none."""
    if journal.period_start != journal.period_end:
        return []
    return flags.get(journal.period_start, [])


def _offered(
    journals: list[m.Journal], record: list[mx.Trip], unit: units.Unit = units.TRADE
) -> dict[int, str]:
    """How each Journal is offered (days_worth_a_look.offer), by one rule for every page.

    One day, one state, one destination (TICKET-906): Your Journals and the calendar read
    the same answer for the same Journal, so a day can't be worth a look on one and
    nothing on the other.
    """
    flags = worth.flags_by_day(record, unit)
    new = recency.new_days(
        [j.period_start for j in journals if j.period_start == j.period_end], recency.today()
    )
    return {j.id: worth.offer(j, flags, new) for j in journals}


@router.post("/leaving-card")
def leaving_card_answer(request: Request, answer: str = Form(None), csrf_token: str = Form(None)):
    return _leaving_card(request, answer, csrf_token)


@router.post("/leaving-card/dismiss")
def leaving_card_dismiss(request: Request, csrf_token: str = Form(None)):
    return _leaving_card(request, None, csrf_token)


def _leaving_card(request: Request, answer: str | None, csrf_token: str | None):
    """Kept once, for a card he was shown; then back to his Journals."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        leaving.record(sess, trader=trader, answer=answer)
        sess.commit()
    return RedirectResponse("/journals", status_code=303)


@router.get("/journals/catch-up", response_class=HTMLResponse)
def journal_catch_up(request: Request, month: str | None = None):
    """Every Journal, a month at a time (TICKET-906; kit screen 18c).

    A day Journal sits on its date, offered as days_worth_a_look.offer says. A week or
    ten-trade Journal is not a day - a marker on one date would claim something happened
    that day - so it is listed under the grid for each month it overlaps.
    """
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        current = gen.newest_first(sess, trader=trader)
        days = {j.period_start: j for j in current if j.period_start == j.period_end}
        periods = [j for j in current if j.period_start != j.period_end]
        dated = [*days, *(d for p in periods for d in (p.period_start, p.period_end))]
        try:
            shown = month_view.month(dated, month)
        except ValueError:
            raise HTTPException(status_code=404) from None
        strip = sorted(
            (p for p in periods if shown and p.period_start[:7] <= shown.key <= p.period_end[:7]),
            key=lambda p: p.period_start,
        )
        return page(
            request,
            "journals_catch_up.html",
            title="Earlier Journals",
            shown=shown,
            days=days,
            strip=strip,
            offered=_offered(current, _record(sess, trader), _unit(sess, trader)),
            answered=remember.answered_days(sess, trader),
            prev_title=month_view.title(shown.prev) if shown and shown.prev else None,
            next_title=month_view.title(shown.next) if shown and shown.next else None,
            changed_ids=gen.changed_by_upload(sess, trader=trader),
        )


@router.post("/journals/{journal_id}/remember")
def journal_remember(
    request: Request, journal_id: int, answer: str = Form(None), csrf_token: str = Form(None)
):
    """Yes or No to "Do you remember this day?", kept with the day's age (TICKET-906).

    A form, not a link: a link anyone could send must not store an answer. Yes opens the
    day's questions; No goes back to its month, where the day stays, answered and writable.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)
        its_month = journal.period_start[:7]
        try:
            remember.record(
                sess, trader=trader, journal=journal, answer=answer or "", on=recency.today()
            )
        except (remember.NotAnAnswer, remember.NotADay):
            raise HTTPException(status_code=400) from None
        sess.commit()
    if answer == remember.NO:
        return RedirectResponse(f"/journals/catch-up?month={its_month}", status_code=303)
    return RedirectResponse(f"/journals/{journal_id}", status_code=303)


IST = timezone(timedelta(hours=5, minutes=30))


def _day_trades(sess, trader: m.Trader, journal: m.Journal) -> list[dict]:
    """The day's trades as the page lists them: in the order opened, with lots on options."""
    trades = trades_of(trips_of(sess, trader, journal))
    sized = {t.trip_id: t.lots for t in _record(sess, trader) if mx.in_lots(t)}
    for trade in trades:
        trade["lots"] = sized.get(trade["trip_id"])
    return trades


def _asks_first(sess, trader: m.Trader, journal: m.Journal, record: list[mx.Trip]) -> bool:
    """TICKET-906: a day neither worth a look nor new asks "Do you remember this day?" first -
    unless he has answered it, or written on it, already."""
    return _at_the_door(
        journal,
        worth.flags_by_day(record, _unit(sess, trader)),
        remember.answered_days(sess, trader),
    )


def _at_the_door(journal: m.Journal, flags: dict, answered) -> bool:
    """The day page opens on "Do you remember this day?", its trades behind the answer."""
    how = worth.offer(journal, flags, recency.new_days([journal.period_start], recency.today()))
    return how == worth.REMEMBER and journal.period_start not in answered


def days_that_show_trades(sess, trader: m.Trader, days: list[str]) -> dict[str, int]:
    """Of these days, each whose one-day Journal opens on its trades, by its Journal's id. A day
    with no Journal of its own, or whose page asks a question before its trades (the remember
    door, 906), is left out, so a link to it goes where its trades are shown instead: "a figure
    opens its evidence" (the day-page ruling, option (a)). One place for the question, so a
    later change to what a day page hides changes every link that reads it."""
    wanted = set(days)
    journals = [
        j
        for j in gen.newest_first(sess, trader=trader)
        if j.period_start == j.period_end and j.period_start in wanted
    ]
    if not journals:
        return {}
    flags = worth.flags_by_day(_record(sess, trader), _unit(sess, trader))
    answered = remember.answered_days(sess, trader)
    return {j.period_start: j.id for j in journals if not _at_the_door(j, flags, answered)}


def _size_line(journal: m.Journal, trades: list[dict], facts: dict) -> str | None:
    """The day's size sentence, when it has one (asking.size_line): a week has none."""
    if journal.period_start != journal.period_end:
        return None
    usual = Decimal(facts["against_your_normal"]["lots_usually"]) or None
    return asking.size_line(journal.period_start, trades, usual)


def _candidates(
    sess,
    trader: m.Trader,
    journal: m.Journal,
    trades: list[dict],
    record: list[mx.Trip],
    *,
    run_said: bool,
) -> list[day_questions.DayQuestion]:
    """The day's question candidates, for the page and the answer route alike.

    The timing candidates read each trade's times, side and session (journal/day_timing) and
    his own median gap over his record, so they are added to copies: the cards' trades are
    untouched. Beside the second-loss line questions_for offers none (rikk, 7 Dec 2026)."""
    if run_said:
        return []
    rows = trips_of(sess, trader, journal)
    instruments = day_timing.instruments_of(rows)
    sessions = day_timing.sessions_for(
        instruments, profiles.load_all(loader.PROFILE_DIR), profiles.lookup
    )
    timed = [dict(t) for t in trades]
    day_timing.enrich(timed, record, instruments, sessions)
    return day_questions.questions_for(timed, context=day_timing.medians(record))


def _its_own(sess, trader: m.Trader, journal: m.Journal, record: list[mx.Trip]) -> list[mx.Trip]:
    """His trades as the upload that wrote this Journal read them: the current record, unless the
    Journal was written from an earlier upload."""
    current = loader.current_import(sess, trader)
    if current and journal.import_id == current.id:
        return record
    return _record(sess, trader, sess.get(m.Import, journal.import_id))


def _day_decisions(
    journal: m.Journal, its_own: list[mx.Trip], listed: set[str]
) -> list[decisions.Decision]:
    """The decisions a day lists under "From your file" (journal/decisions.py), read now from the
    day's trades in every book; nothing is stored. A week or ten-trade Journal lists none."""
    if journal.period_start != journal.period_end:
        return []
    day = [t for t in its_own if t.trading_day == journal.period_start]
    return decisions.of_the_day(day, listed)


def _capped(
    questions: list[day_questions.DayQuestion],
    *,
    ask_wtp: bool,
    ask_first: bool,
    size_said: bool,
    stated: frozenset[str] = frozenset(),
) -> list[day_questions.DayQuestion]:
    """The day question a page shows, decided here for the page and the answer route alike, so
    only a question the page showed is answered (TICKET-915, as amended 7 Dec 2026):
    - none behind the "Do you remember this day?" door;
    - none that a line already on the page states: the size question when the size line is on
      (and none at all beside the second-loss line, which questions_for decides), and none a
      listed decision states (``stated``, journal/decisions.py);
    - then one at most, inside what the pay question leaves of the day's three taps."""
    if ask_first:
        return []
    if size_said:
        questions = [q for q in questions if q.key != "size_up"]
    questions = [q for q in questions if q.key not in stated]
    room = max(taps.MAX_A_DAY - int(ask_wtp), 0)
    return questions[: min(taps.DAY_QUESTIONS, room)]


def _questions_of(sess, trader: m.Trader, journal: m.Journal) -> list[day_questions.DayQuestion]:
    """TICKET-915: the day's questions as its page shows them. A week or ten-trade Journal is
    not a day: none."""
    if journal.period_start != journal.period_end:
        return []
    record = _record(sess, trader)
    trades = _day_trades(sess, trader, journal)
    stored = json.loads(journal.sections)
    facts = sec.with_history(stored, record) if record else stored
    run_said = moment.of_the_day(record, journal.period_start) is not None
    listed = _day_decisions(
        journal, _its_own(sess, trader, journal, record), {t["trip_id"] for t in trades}
    )
    return _capped(
        _candidates(sess, trader, journal, trades, record, run_said=run_said),
        ask_wtp=wtp.asked_here(sess, trader=trader, journal=journal),
        ask_first=_asks_first(sess, trader, journal, record),
        size_said=_size_line(journal, trades, facts) is not None,
        stated=decisions.stated_questions(listed),
    )


@router.get("/journals/answers", response_class=HTMLResponse)
def journal_answers(request: Request):
    """Everything he has said to the day's questions, newest first (TICKET-915, gate 3).

    His words, the day and when - and nothing else: no result beside an answer, no count, no
    ranking. Declared before /journals/{journal_id}, which would read "answers" as an id.
    """
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        rows = [
            {
                "journal_id": r.journal_id,
                "trading_day": r.trading_day,
                "question_text": r.question_text,
                "answer": day_answers.LABELS[r.answer],
                "when": formatting.day(r.answered_at.astimezone(IST).date().isoformat()),
            }
            for r in day_answers.history(sess, trader)
        ]
        return page(request, "journal_answers.html", title="What you have said", rows=rows)


@router.post("/journals/{journal_id}/day-answer")
def journal_day_answer(
    request: Request,
    journal_id: int,
    key: str = Form(None),
    answer: str = Form(None),
    csrf_token: str = Form(None),
):
    """One answer to one of the day's questions (TICKET-915).

    A form, so a link can't store an answer. "This looks wrong" is also reported the way
    the report's own days are (feedback.flag_day), so there is one place to read it.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)
        try:
            day_answers.record(
                sess,
                trader=trader,
                journal=journal,
                key=key or "",
                answer=answer or "",
                questions=_questions_of(sess, trader, journal),
            )
        except (day_answers.NotAnAnswer, day_answers.NotAQuestion, day_answers.NotADay):
            raise HTTPException(status_code=400) from None
        if answer == day_answers.WRONG:
            current = loader.current_import(sess, trader)
            feedback.flag_day(
                sess,
                trader=trader,
                import_id=current.id if current else journal.import_id,
                trading_day=journal.period_start,
                note=None,
            )
        sess.commit()
    return RedirectResponse(f"/journals/{journal_id}", status_code=303)


@router.get("/journals/{journal_id}", response_class=HTMLResponse)
def journal_page(request: Request, journal_id: int):
    """A Journal. A day reads as its story (journal_day): its taps one at a time
    before the result, then the day; a week or ten-trade Journal keeps journal.html."""
    return _day_page(request, journal_id)


def day_context(request: Request, journal_id: int) -> dict:
    """The day page's context as its route decides it, with ``template`` naming the page it would
    draw, read without drawing it, without marking the day opened and without writing anything
    (the session is never committed). The Journal tab asks the day's next question from it, so
    the question there is the one the day page asks."""
    seen: dict = {}

    def keep(_request: Request, template: str, **context) -> None:
        seen.update(context, template=template)

    _day_page(request, journal_id, render=keep, read_only=True)
    return seen


def _day_page(request: Request, journal_id: int, render=None, read_only: bool = False):
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)
        ctx = journal_context(request, sess, trader, journal, read_only=read_only)
        if journal.period_start == journal.period_end:
            from services.production.api import journal_day

            return (render or page)(
                request, "journal_day.html", **journal_day.story(sess, trader, ctx)
            )
        return (render or page)(request, "journal.html", **ctx)


def journal_context(
    request: Request, sess, trader: m.Trader, journal: m.Journal, read_only: bool = False
) -> dict:
    """Everything a Journal's page reads, decided once: journal.html draws it for a week, and
    journal_day arranges it as a day's story. Commits (it marks the Journal
    opened and lets the pay question settle where it asks), unless ``read_only``: then nothing
    is written, for a page that asks how far he is through a day without opening it."""
    if not read_only:
        gen.mark_opened(sess, journal)
        sess.commit()

    # Its whole-history facts read from his record now, so the paragraph and the size
    # sentence below state one usual size and one count of days (sections.with_history).
    record = _record(sess, trader)
    stored = json.loads(journal.sections)
    facts = sec.with_history(stored, record) if record else stored
    one_day = journal.period_start == journal.period_end
    # A day opens with the day page's shape and its sentence, which say how far up, how far
    # down and how it finished; only the count and the gross line stay beside it.
    trips = trips_of(sess, trader, journal)
    imp = sess.get(m.Import, journal.import_id)
    assert imp is not None  # journal.import_id is a non-null foreign key
    # The figures' basis is said once on the page, true for these trades: every one after
    # charges, the trades' line says "Result is net."; otherwise one line here.
    basis = charge_record.basis_of(sess, imp, trips)
    known = bool(basis.net or basis.unpriced or basis.gross)
    gross = None if not known else False
    paragraphs = [
        *(
            prose.day_lines(facts, gross=gross)
            if one_day
            else prose.render_marked(facts, gross=gross)
        ),
        *charges_words.basis_lines(basis, prose.GROSS),
    ]
    current = loader.current_import(sess, trader)
    trades = trades_of(trips)
    # A card is headed by the view the trade lists draw from (scope_map.trade), so a card
    # and that trade's row on a list never describe it differently (TICKET-1149).
    its_own = _its_own(sess, trader, journal, record)
    read = {t.trip_id: t for t in its_own}
    # A card prints its trade's one figure, the day page's (SM.trade_nets over his record,
    # TICKET-1167), so a card and every list that names the trade never stand a rupee apart.
    printed = SM.trade_nets(its_own)
    rows = [
        {
            "trip_id": t["trip_id"],
            "net": printed.get(t["trip_id"], t["net"]),
            "trade": SM.trade(read[t["trip_id"]], n, printed)
            if t["trip_id"] in read
            else {"instrument": t["symbol"]},
        }  # unreadable without a profile: its name only
        for n, t in enumerate(trades, start=1)
    ]

    sized = {t.trip_id: t.lots for t in record if mx.in_lots(t)}
    for trade in trades:
        trade["lots"] = sized.get(trade["trip_id"])
    asks = asking.trades_to_ask(trades)
    asked = [{**rows[a.index], "why": a.why} for a in asks]
    chosen = {a.index for a in asks}
    rest = [row for i, row in enumerate(rows) if i not in chosen]

    answers = {
        t["trip_id"]: {
            name: fields.current(sess, journal=journal, field=name, trip_id=t["trip_id"])
            for name in ANSWERED_ON_A_CARD
        }
        for t in trades
    }
    # Three taps a day at most, picked in one place. The pay question, when this page asks
    # it, is one of the three; the "do you remember" door comes before the page and is not.
    # Never on his worst day to date (the founder's ruling): read against the record this page
    # reads.
    ask_wtp = (
        wtp.would_ask_here(sess, trader=trader, journal=journal, trades=record)
        if read_only
        else wtp.ask_here(sess, trader=trader, journal=journal, trades=record)
    )
    # TICKET-915's day questions are taps too, after the pay question and before the cards
    # (rikk on TICKET-1012, 3 Dec 2026). The remember door shows neither, so it asks none.
    ask_first = _asks_first(sess, trader, journal, record)
    size_line = _size_line(journal, trades, facts)
    # TICKET-1150: only a day, and only where chapter 3's condition held on it. Beside it
    # the day asks no question and the cards keep the taps (rikk, 7 Dec 2026).
    the_moment = moment.of_the_day(record, journal.period_start) if one_day else None
    # The founder's ruling of 21 Dec 2026 (TICKET-1240): the day's decisions his fills prove,
    # read now and never stored, so the Journal's version, answers and read mark stay as they
    # are. A question one of them already states is not asked.
    listed = _day_decisions(journal, its_own, {t["trip_id"] for t in trades})
    questions = (
        _capped(
            _candidates(sess, trader, journal, trades, record, run_said=the_moment is not None),
            ask_wtp=ask_wtp,
            ask_first=ask_first,
            size_said=size_line is not None,
            stated=decisions.stated_questions(listed),
        )
        if one_day
        else []
    )
    day_latest = day_answers.latest_by_key(sess, trader, journal.period_start)
    picked: dict[str, list[str]] = {}
    for trip_id, name in taps.pick(
        [row["trip_id"] for row in asked],
        day_questions=int(ask_wtp) + len(questions),
        stated=decisions.stated_taps(listed),
    ):
        picked.setdefault(trip_id, []).append(name)
    # Each line opens its trade's card. A card folded under "The other trades" is reached by
    # a link that opens the fold (?trade=), so it works with JavaScript off. Each line names
    # its trade in its card head's own words (rikk's review of 22 Dec 2026).
    folded = {row["trip_id"] for row in rest}
    named = {row["trip_id"]: row["trade"]["instrument"] for row in rows}
    decision_lines = [
        {
            **line,
            "instrument": named.get(line["trip_id"], ""),
            "href": (
                f"/journals/{journal.id}?{urlencode({'trade': line['trip_id']})}"
                if line["trip_id"] in folded
                else ""
            )
            + f"#trade-{line['trip_id']}",
        }
        for line in decisions.lines(listed, journal.period_start)
    ]
    opened_trade = request.query_params.get("trade")
    # The day shows the first moments and folds the rest; a link to a trade with a moment
    # in the fold opens it, as it opens "The other trades" (works with JavaScript off).
    moments_open = opened_trade in {line["trip_id"] for line in decision_lines[decisions.SHOWN :]}
    cards = {
        t["trip_id"]: _card(picked.get(t["trip_id"], []), answers[t["trip_id"]]) for t in trades
    }
    # TICKET-1162: "Re-live this trade", on an old trade whose day has stored bars. A link to
    # its own page, so its one tap is never one of the day's three.
    prices, on = MC.prices(), RL.today()
    legs = _legs(trips)
    # The minute before his entry: the reading 899's job stored, read as 899's page reads it.
    # Nothing here touches a bar; no stored reading is no line.
    readings = AC.load(sess, imp).get("trades", {})
    for trip_id, card in cards.items():
        # a stored trip always has its exchange and symbol (a checked round trip)
        relived = (
            RL.trade_of(
                read[trip_id], prices.underlying_of(*cast("tuple[str, str]", legs[trip_id]))
            )
            if trip_id in read and trip_id in legs
            else None
        )
        card["relive"] = RL.href(journal.id, relived, prices, on)
        card["minute_before"] = BC.minute_before(trip_id, readings.get(trip_id))
    # The shape and the day's result open once every question the day asks is answered,
    # or he skips them (a plain link, so no JavaScript); until then the day shows its count.
    day_trips = [t for t in record if t.trip_id in cards] if one_day else []
    waiting = (
        ask_first
        or any(q.key not in day_latest for q in questions)
        or any(
            answers[trip_id][name] is None for trip_id, names in picked.items() for name in names
        )
    )
    skipped = request.query_params.get("then") == "day"
    path = (
        day_chart.view(mx.day_path(day_trips))
        if day_trips and (skipped or not waiting) and day_chart.drawable(day_trips)
        else None
    )
    same_day_net = (
        sum((t.net for t in day_trips if t.closed_same_day), Decimal(0))
        if any(t.closed_same_day for t in day_trips)
        else None
    )
    # A losing day beside his usual losing day, with the rest of the day's result. The day is
    # every trade opened on it; the usual is same-day trades only (definitions section 10).
    usual = (
        mx.usual_losing_day(mx.daily_series(record), journal.period_start, mx.losing_days(record))
        if path is not None
        else None
    )
    # Previous and next across trading days: a day with no trades has no page.
    day_list = sorted(
        (j for j in gen.newest_first(sess, trader=trader) if j.period_start == j.period_end),
        key=lambda j: j.period_start,
    )
    at = None
    if one_day:
        at = next(
            (i for i, j in enumerate(day_list) if j.period_start == journal.period_start), None
        )
    prev_day = day_list[at - 1] if at else None
    next_day = day_list[at + 1] if at is not None and at + 1 < len(day_list) else None
    if not read_only:
        sess.commit()
    return dict(
        title=f"Your Journal, {formatting.day(journal.period_start)}",
        back=SM.back_from(request.query_params.get("from"), len(mx.five_worst_days(record).days)),
        journal=journal,
        paragraphs=paragraphs,
        rows=asked,
        answers=answers,
        cards=cards,
        moment=the_moment,
        rest_rows=rest,
        rest_answered=opened_trade in folded
        or any(answers[row["trip_id"]][name] for row in rest for name in ANSWERED_ON_A_CARD),
        trades_heading=(
            {1: "One trade worth a minute", 2: "Two trades worth a minute"}[len(asked)]
            if rest
            else None
        ),
        flags=_flags_on(journal, worth.flags_by_day(record, _unit(sess, trader))),
        size_line=size_line,
        changed_ids=gen.changed_by_upload(sess, trader=trader),
        earlier_id=gen.earlier_with_other_trades(sess, journal),
        choice_prompts=CHOICE_PROMPTS,
        all_net=basis.all_net,
        # His record's count, not this Journal's upload: one left alone by a later
        # reading keeps its import, and that import's refusals may no longer be his.
        uncounted=current.trips_refused if current else 0,
        read_again=bool(imp and persist.read_with_newer_code(sess, imp)),
        set_aside=bool(imp and persist.set_aside_more(sess, imp)),
        # Typed before the taps-only rule; shown read-only, never asked again.
        note=fields.current(sess, journal=journal, field="note", trip_id=None),
        ask_wtp=ask_wtp,
        wtp_question=wtp.QUESTION,
        ask_first=ask_first,
        prev_day=prev_day,
        next_day=next_day,
        path=path,
        same_day_net=same_day_net,
        usual=usual,
        skip_to_day=bool(day_trips) and path is None,
        day_questions=questions,
        day_latest=day_latest,
        decision_lines=decision_lines,
        moments_shown=decisions.SHOWN,
        moments_open=moments_open,
        # What the day's story page (journal_day) reads beside the context above.
        record=record,
        held_said=bool(facts.get("held")),
        revealed=bool(day_trips) and (skipped or not waiting),
        skipped=skipped,
        opened_trade=opened_trade,
        opened_order=[t["trip_id"] for t in trades],
    )


@router.post("/journals/{journal_id}/field")
def journal_field(
    request: Request,
    journal_id: int,
    field: str = Form(None),
    value: str = Form(""),
    trip_id: str | None = Form(None),
    reason: str = Form(None),
    stop: str = Form(None),
    exit_how: str = Form(None),
    target: str = Form(None),
    planned: str = Form(None),
    planned_sl: str = Form(None),
    rationale: str = Form(None),
    stop_existed_at_entry: str = Form(None),
    csrf_token: str = Form(None),
):
    """One tap: a chip is a submit button, so a tap posts its own answer and saves it, with
    no Save button and no JavaScript.

    Only a fixed question's fixed answer is taken. A typed field -- the stop, the reason and
    the chart question that were typed boxes, or the note -- is refused, even sent beside a
    tap (rikk, 1 Dec 2026: the trader's input is a tap, never typed text). What he typed before
    stays in his history.

    Edits are append-only versions (PRD 7.4), so a tap that repeats the answer on record
    writes nothing: a row recording that he did not change his mind is not a new answer.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    if field in fields.TYPED or any(
        given is not None for given in (planned_sl, rationale, stop_existed_at_entry)
    ):
        raise HTTPException(status_code=400)
    submitted: dict[str, str] = {}
    if field is not None:
        submitted[field] = value
    for name, given in (
        ("reason", reason),
        ("stop", stop),
        ("exit_how", exit_how),
        ("target", target),
        ("planned", planned),
    ):
        if given is not None:
            submitted[name] = given
    if not submitted or any(name not in fields.CHOICES for name in submitted):
        raise HTTPException(status_code=400)

    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)

        trip_id = trip_id or None
        trip_entry = trip_exit = None
        if trip_id is not None:
            trip = sess.scalars(
                select(m.Trip)
                .join(m.Import, m.Trip.import_id == m.Import.id)
                .where(
                    m.Import.trader_id == trader.id,
                    or_(m.Trip.trip_id == trip_id, m.Trip.position_id == trip_id),
                )
            ).first()
            if trip is None:
                raise HTTPException(status_code=404)
            trip_entry, trip_exit = trip.entry_ts, trip.exit_ts

        try:
            for name, given in submitted.items():
                on_record = fields.current(sess, journal=journal, field=name, trip_id=trip_id)
                if on_record is not None and (on_record.value or "") == given:
                    continue
                if on_record is None and not given.strip():
                    continue
                fields.record(
                    sess,
                    journal=journal,
                    field=name,
                    value=given,
                    trip_id=trip_id,
                    trip_entry=trip_entry,
                    trip_exit=trip_exit,
                )
        except fields.UnknownField:
            raise HTTPException(status_code=400) from None
        sess.commit()
    return RedirectResponse(f"/journals/{journal_id}", status_code=303)


def _legs(trips: list[m.Trip]) -> dict[str, tuple[str | None, str | None]]:
    """Which instrument each trade was, by the id a card uses: a position's legs share one."""
    legs: dict[str, tuple[str | None, str | None]] = {}
    for trip in trips:
        legs.setdefault(trip.position_id or trip.trip_id, (trip.exchange, trip.symbol))
    return legs


def _relive_trade(sess, trader: m.Trader, journal: m.Journal, trip_id: str, prices):
    """(the trade's legs, the trade as the re-live reads it or None). A trade not on this
    Journal is not found."""
    legs = [t for t in trips_of(sess, trader, journal) if (t.position_id or t.trip_id) == trip_id]
    if not legs:
        raise HTTPException(status_code=404)
    read = {t.trip_id: t for t in _record(sess, trader, sess.get(m.Import, journal.import_id))}
    if trip_id not in read:
        return legs, None
    return legs, RL.trade_of(read[trip_id], prices.underlying_of(legs[0].exchange, legs[0].symbol))


# TICKET-1162: re-live one of his own trades.
@router.get("/journals/{journal_id}/relive/{trip_id}", response_class=HTMLResponse)
def journal_relive(request: Request, journal_id: int, trip_id: str, bar: int = 0, whole: int = 0):
    """One of his own trades again, a bar at a time. Each step is a plain link,
    and a step's page carries only the bars on its screen (relive.step)."""
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)
        prices = MC.prices()
        _, trade = _relive_trade(sess, trader, journal, trip_id, prices)
        given = fields.current(sess, journal=journal, field=RL.FIELD, trip_id=trip_id)
    shown = {
        "title": "Re-live this trade",
        "journal": journal,
        "trade": trade,
        "old_after": RL.OLD_AFTER_DAYS,
        "window": RL.WINDOW_BARS,
    }
    if trade is not None and not RL.old_enough(trade.day, RL.today()):
        return page(request, "journal_relive.html", **shown, why="recent")
    series = RL.stored(prices, trade) if trade is not None else None
    if series is None:
        return page(request, "journal_relive.html", **shown, why="no_bars")
    opens, ends = prices.session(trade.underlying)
    return page(
        request,
        "journal_relive.html",
        **shown,
        why=None,
        step=RL.step(series, trade, bar, opens, ends, whole=bool(whole)),
        question=fields.QUESTIONS[RL.FIELD],
        choices=fields.CHOICES[RL.FIELD],
        given=given.value if given else None,
    )


@router.post("/journals/{journal_id}/relive/{trip_id}/again")
def journal_relive_again(
    request: Request,
    journal_id: int,
    trip_id: str,
    again: str = Form(None),
    bar: int = Form(0),
    whole: int = Form(0),
    csrf_token: str = Form(None),
):
    """ "Would you take it again?": one tap, kept on that trade as a Journal answer. Stamped by
    fields.record against the trade's own exit, so after close; a repeat of the answer on
    record writes nothing."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    if again not in {value for value, _ in fields.CHOICES[RL.FIELD]}:
        raise HTTPException(status_code=400)
    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)
        legs, trade = _relive_trade(sess, trader, journal, trip_id, MC.prices())
        if trade is None or not RL.old_enough(trade.day, RL.today()):
            raise HTTPException(status_code=400)
        on_record = fields.current(sess, journal=journal, field=RL.FIELD, trip_id=trip_id)
        if on_record is None or on_record.value != again:
            fields.record(
                sess,
                journal=journal,
                field=RL.FIELD,
                value=again,
                trip_id=trip_id,
                trip_entry=min(t.entry_ts for t in legs),
                trip_exit=max(t.exit_ts for t in legs),
            )
        sess.commit()
    return RedirectResponse(
        f"/journals/{journal_id}/relive/{trip_id}?bar={max(bar, 0)}"
        f"{'&whole=1' if whole else ''}#again",
        status_code=303,
    )


@router.post("/journals/{journal_id}/wtp")
def journal_wtp(
    request: Request,
    journal_id: int,
    answer: str = Form(...),
    free_text: str = Form(""),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    if free_text.strip():  # the answer is a tap, never typed words (rikk, 1 Dec 2026)
        raise HTTPException(status_code=400)

    with make_session(request.app.state.engine) as sess:
        trader, elsewhere = _gate(request, sess)
        if elsewhere is not None:
            return elsewhere
        journal = _owned(sess, trader, journal_id)
        try:
            wtp.record(
                sess,
                trader=trader,
                journal=journal,
                answer=answer,
                free_text=free_text,
                trades=_record(sess, trader),
            )
        except wtp.NotAnAnswer:
            raise HTTPException(status_code=400) from None
        sess.commit()
    return RedirectResponse(f"/journals/{journal_id}", status_code=303)
