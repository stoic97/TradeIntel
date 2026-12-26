"""The challenge: start one by taps, see how far it has got after every upload,
finish or stop it, and, if he wants, share its card by a link he can take away again.

Counts only (``rules.challenge``). The public card at ``/c/<token>`` carries the rules' words
and the counts, never a rupee result, his name or his login id, and needs no sign-in.
"""

from __future__ import annotations

import json
import secrets
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.api import formatting, record_words
from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.api.routes_identity import page, require_csrf
from services.production.api.routes_rules import (
    EXPIRED,
    STANDING,
    _chip,
    _declare,
    _rules,
    _signed_in,
    in_force,
    rule_words,
)
from services.production.ctr.profiles import registry as profiles
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.rules import challenge as C
from services.shared.market import closures

router = APIRouter()

NOT_UPDATED = "Calendar not updated yet: days after {} are not counted until it is."
"""Past his exchange's last announced day: no day is assumed, and no file is asked for."""


class _Calendar:
    """The days of the exchange a challenge was started on, in the sessions he trades there.

    Both are worked out once, from his current file, when he starts it (``at_start``) and kept
    on the challenge row; every count after that reads them back (``of``). A later upload, with
    another majority of trades on another exchange, never re-dates a challenge's days."""

    def __init__(self, exchange: str, sessions):
        self.exchange, self.sessions = exchange, frozenset(sessions)
        self.calendar = closures.calendars()[exchange]

    @classmethod
    def at_start(cls, sess, trader) -> _Calendar:
        """The exchange most of his trades are on (``closures.main_exchange``), from his current
        file."""
        imp = loader.current_import(sess, trader)
        rows = (
            []
            if imp is None
            else sess.execute(
                select(m.Trip.exchange, m.Trip.entry_ts).where(m.Trip.import_id == imp.id)
            ).all()
        )
        return cls(*closures.main_exchange([tuple(r) for r in rows]))

    @classmethod
    def of(cls, row: m.Challenge) -> _Calendar:
        return cls(row.main_exchange, row.main_sessions.split(","))

    @property
    def stored_sessions(self) -> str:
        return ",".join(sorted(self.sessions))

    def is_open(self, day: date) -> bool | None:
        return self.calendar.is_open(day, self.sessions)

    def closes(self) -> time:
        """When his exchange's session closes, as its instruments' profiles give it."""
        return max(
            p.session_end
            for (exchange, _symbol), p in profiles.load_all(loader.PROFILE_DIR).items()
            if exchange == self.exchange
        )


def _last_file_day(trips) -> date | None:
    return max((date.fromisoformat(t.trading_day) for t in trips), default=None)


def _latest(sess, trader) -> m.Challenge | None:
    return sess.scalars(
        select(m.Challenge)
        .where(m.Challenge.trader_id == trader.id)
        .order_by(m.Challenge.id.desc())
        .limit(1)
    ).first()


def _days(row: m.Challenge, cal: _Calendar) -> list[date]:
    """Its trading days from its first, as far as the calendar can date them."""
    return C.days_from(
        date.fromisoformat(row.start_day) - timedelta(days=1), row.length, cal.is_open
    )


def _progress(sess, trader, row: m.Challenge, trips, cal: _Calendar | None = None) -> C.Progress:
    ids = json.loads(row.rule_ids)
    rules = [r for r in _rules(sess, trader) if r.id in ids]
    rules.sort(key=lambda r: ids.index(r.id))
    cal = cal or _Calendar.of(row)
    days, last = _days(row, cal), _last_file_day(trips)
    counted = C.stopped_on(row.card_line) if row.ended_how == "stopped" else None
    if counted is not None:  # a stopped one counts the days it had when it stopped, never more
        last = days[counted - 1] if counted else None
    elif row.ended_at is not None and last is not None:
        last = min(last, row.ended_at.astimezone(closures.IST).date())
    return C.progress(days, rules, trips, last, row.length)


def _end(row: m.Challenge, progress: C.Progress, how: str) -> None:
    """End it and keep its card as it reads now: a card is counted as at the moment it ended,
    never recounted from a later upload."""
    row.ended_at, row.ended_how = datetime.now(UTC), how
    row.card_line = C.card_line(progress, stopped=how == "stopped")


def _shown_card(sess, row: m.Challenge) -> str | None:
    """An ended card as it is shown: the counts its stored line keeps, and its rules' words worked
    out from the challenge's own rules, as the rules page says them. Only the challenge row and its
    rules are read, never his record. A rule no longer there leaves the stored words, and the
    stored line itself is never rewritten."""
    ids = json.loads(row.rule_ids)
    found = {
        r.id: r
        for r in sess.scalars(
            select(m.RuleDeclaration).where(
                m.RuleDeclaration.trader_id == row.trader_id, m.RuleDeclaration.id.in_(ids)
            )
        )
    }
    words = (
        ", ".join(rule_words(found[i]) for i in sorted(ids))
        if ids and all(i in found for i in ids)
        else None
    )
    return C.with_rules(row.card_line, words)


def _view(sess, trader, row: m.Challenge, trips) -> dict:
    """How far it has got, and the card; a challenge the files now cover ends as finished."""
    cal = _Calendar.of(row)
    progress = _progress(sess, trader, row, trips, cal)
    if row.ended_at is None and progress.finished:
        _end(row, progress, "finished")
        sess.commit()
    card = None
    if row.ended_at is not None:
        if row.card_line is None:  # ended before its line was stored: stored now, once
            row.card_line = C.card_line(progress, stopped=row.ended_how == "stopped")
            sess.commit()
        card = _shown_card(sess, row)
    not_updated = None
    if progress.undated:
        not_updated = NOT_UPDATED.format(formatting.day(cal.calendar.through.isoformat()))
    # An ended card keeps the counts it ended with, here as on /c/<token>: its stored line's.
    return {
        "row": row,
        "progress": progress,
        "running": row.ended_at is None,
        "card": card,
        "stored": C.read_card(card),
        "not_updated": not_updated,
        "calendar": cal,
    }


@router.get("/challenge", response_class=HTMLResponse)
def challenge_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        trips, _imp = loader.load_for(sess, trader)
        row = _latest(sess, trader)
        view = _view(sess, trader, row, trips) if row is not None else None
        rules = sorted(_rules(sess, trader), key=lambda r: (r.declared_at, r.id), reverse=True)
    # The address he copies and sends: the request's own host, so it opens in a new window.
    token = view["row"].share_token if view is not None else None
    share_url = f"{str(request.base_url).rstrip('/')}/c/{token}" if token else None
    return page(
        request,
        "challenge.html",
        title="Your challenge",
        view=view,
        rules=rules,
        lengths=C.LENGTHS,
        most=C.MAX_RULES,
        share_url=share_url,
    )


@router.post("/challenge/start")
def challenge_start(
    request: Request,
    length: str = Form(""),
    rule: Annotated[list[str] | None, Form()] = None,
    csrf_token: str = Form(None),
):
    rule = rule or []
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        mine = {r.id for r in _rules(sess, trader)}
        chosen = [int(r) for r in dict.fromkeys(rule) if r.isdigit() and int(r) in mine]
        if (
            not length.isdigit()
            or int(length) not in C.LENGTHS
            or not 1 <= len(chosen) <= C.MAX_RULES
            or len(chosen) != len(set(rule))
        ):
            return HTMLResponse(
                "Choose 10 or 20 trading days and one to three of the rules you set.",
                status_code=400,
            )
        if _running(sess, trader):
            return HTMLResponse(RUNNING, status_code=409)
        _start(sess, trader, chosen, int(length))
    return RedirectResponse("/challenge", status_code=303)


RUNNING = "A challenge is already running."


def _running(sess, trader) -> bool:
    latest = _latest(sess, trader)
    return latest is not None and latest.ended_at is None


def _start(sess, trader, rule_ids: list[int], length: int) -> None:
    """Start a challenge on these rules: from the next exchange trading day after today and after
    the last day in his file (``challenge.first_base``), on the exchange most of his trades are
    on. The one place a challenge row is made, for the challenge page and the one-tap start."""
    trips, _imp = loader.load_for(sess, trader)
    base = C.first_base(trader_today(), _last_file_day(trips))
    # Past the calendar the day can't be dated yet: it counts from the first day it can.
    cal = _Calendar.at_start(sess, trader)
    first = (C.days_from(base, 1, cal.is_open) or [base + timedelta(days=1)])[0]
    _take_links_down(sess, trader)  # an earlier card's link never outlives the page that removes it
    sess.add(
        m.Challenge(
            trader_id=trader.id,
            rule_ids=json.dumps(rule_ids),
            length=length,
            start_day=first.isoformat(),
            started_at=datetime.now(UTC),
            main_exchange=cal.exchange,
            main_sessions=cal.stored_sessions,
        )
    )
    sess.commit()


ONE_TAP_LENGTH = 10
"""The one-tap start's length: "Take a 10-day challenge."."""


@router.post("/challenge/begin")
def challenge_begin(
    request: Request,
    factor: str = Form(""),
    value: str = Form(""),
    length: str = Form(str(ONE_TAP_LENGTH)),
    rule: Annotated[list[str] | None, Form()] = None,
    csrf_token: str = Form(None),
):
    """One tap from the Rules hero: save the rule as Set a rule saves it (or reuse the same rule
    already in force) and start a challenge on it as the challenge page starts one, in one
    request and one commit. Then the Rules tab, whose hero shows it running.

    From a finished challenge the tap names its rules instead (``rule``, his own
    rule ids, one to three, as the challenge page takes them) and 10 or 20 days: nothing is
    saved but the new challenge."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    if not length.isdigit() or int(length) not in C.LENGTHS:
        return HTMLResponse("That is not one of the choices.", status_code=400)
    chip = None if rule else _chip(factor, value)
    if not rule and chip is None:
        return HTMLResponse("That is not one of the choices.", status_code=400)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        if rule:
            mine = {r.id for r in _rules(sess, trader)}
            ids = [int(r) for r in dict.fromkeys(rule) if r.isdigit() and int(r) in mine]
            if not 1 <= len(ids) <= C.MAX_RULES or len(ids) != len(set(rule)):
                return HTMLResponse("That is not one of the choices.", status_code=400)
        if _running(sess, trader):
            return HTMLResponse(RUNNING, status_code=409)
        if not rule:
            assert chip is not None  # refused above when neither is given
            found = in_force(sess, trader, factor, chip)
            if found is None:
                found = _declare(sess, trader, factor, chip, STANDING, commit=False).id
            ids = [found]
        _start(sess, trader, ids, int(length))
    return RedirectResponse("/rules", status_code=303)


def _take_links_down(sess, trader) -> None:
    for row in sess.scalars(
        select(m.Challenge).where(
            m.Challenge.trader_id == trader.id, m.Challenge.share_token.is_not(None)
        )
    ):
        row.share_token = None


def _ended(request: Request, csrf_token: str | None, change) -> RedirectResponse | HTMLResponse:
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        row = _latest(sess, trader)
        if row is None:
            return HTMLResponse("There is no challenge.", status_code=404)
        refused = change(sess, trader, row)
        if refused:
            return HTMLResponse(refused, status_code=409)
        sess.commit()
    return RedirectResponse("/challenge", status_code=303)


@router.post("/challenge/stop")
def challenge_stop(request: Request, csrf_token: str = Form(None)):
    def stop(sess, trader, row):
        if row.ended_at is not None:
            return "This challenge has already ended."
        trips, _imp = loader.load_for(sess, trader)
        _end(row, _progress(sess, trader, row, trips), "stopped")
        return None

    return _ended(request, csrf_token, stop)


@router.post("/challenge/share")
def challenge_share(request: Request, csrf_token: str = Form(None)):
    def share(sess, trader, row):
        if row.ended_at is None:
            return "A challenge can be shared once it has ended."
        row.share_token = row.share_token or secrets.token_urlsafe(16)
        return None

    return _ended(request, csrf_token, share)


@router.post("/challenge/unshare")
def challenge_unshare(request: Request, csrf_token: str = Form(None)):
    def unshare(sess, trader, row):
        _take_links_down(sess, trader)  # every link of his, not only the newest card's

    return _ended(request, csrf_token, unshare)


@router.get("/c/{token}", response_class=HTMLResponse)
def shared_card(request: Request, token: str):
    """The completion card for anyone with the link: counts and the rules' words, nothing else.

    Drawn from the challenge row and its rules: the counts stored when it ended, the rules'
    words as the rules page says them. The owner's record is
    never read here, so nothing of it can reach a visitor, and a record that can't be read
    leaves the card as it was."""
    with make_session(request.app.state.engine) as sess:
        row = (
            sess.scalars(select(m.Challenge).where(m.Challenge.share_token == token)).first()
            if token
            else None
        )
        if row is None or row.ended_at is None:
            raise HTTPException(status_code=404)
        # A row that ended before its line was stored has none until the owner's next look at
        # /challenge stores it; until then a visitor reads the neutral sentence.
        card = _shown_card(sess, row) or record_words.CARD_UNAVAILABLE
    return page(request, "challenge_shared.html", title="A challenge, finished on Scope", card=card)


TRADES_TITLE = "Your challenge: the trades"


@router.get("/challenge/trades", response_class=HTMLResponse)
def challenge_trades(request: Request, rule: str | None = None, days: str | None = None):
    """The trades behind a count on the challenge page, as every count in Scope opens its trades:
    the days so far (no query), the trades that broke a rule (``days=broken``), the trades on the
    days that broke none (``days=kept``, an ended card's count), and one rule's kept days or the
    trades that broke it (``rule=<id>&days=kept|broken``)."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        row = _latest(sess, trader)
        if row is None:
            raise HTTPException(status_code=404)
        trips, _imp = loader.load_for(sess, trader)
        progress = _progress(sess, trader, row, trips)
    in_file = {d.day.isoformat() for d in progress.days if d.state != C.NOT_YET}
    mine = [t for t in trips if t.trading_day in in_file]
    chosen = None
    if rule is None and days is None:
        which, shown = "so-far", mine
    elif rule is None and days == "broken":
        broke = set(progress.broken_trades)
        which, shown = "broken", [t for t in mine if t.trip_id in broke]
    elif rule is None and days == "kept":
        off = {d.day.isoformat() for d in progress.days if d.state == C.BROKEN}
        which, shown = "kept", [t for t in mine if t.trading_day not in off]
    else:
        chosen = next((rp for rp in progress.rules if str(rp.rule.id) == rule), None)
        if chosen is None or days not in ("kept", "broken"):
            raise HTTPException(status_code=404)
        if days == "kept":
            off = {d.isoformat() for d in chosen.broken_days}
            which, shown = "rule-kept", [t for t in mine if t.trading_day not in off]
        else:
            broke = set(chosen.broken_trades)
            which, shown = "rule-broken", [t for t in mine if t.trip_id in broke]
    return page(
        request,
        "challenge_trades.html",
        title=TRADES_TITLE,
        which=which,
        p=progress,
        rp=chosen,
        total=len(shown),
        groups=SM.groups("challenge", {"trips": trips}, only=shown),
    )
