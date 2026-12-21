"""Rules he sets by tapping, and whether he kept them (TICKET-922).

**His rules, our counting, never our suggestion.** These screens record what he chose,
when he chose it, and what happened after. They never propose a rule, rank one, choose a
chip in advance, or call a rule good; every chip is shown alike, in the order
``rules.chips`` lists it. Every input is a tap: a button carrying a chip's value, never
a text box. A chip the lists don't hold is refused.

A rule is never edited. Tapping again sets a newer one, which governs only the trades
opened after it (``rules.adherence``), so a rule a trade was matched to can't change.

Three screens, cheapest first: before the session (today's limit, most trades, what
would make me stop), a standing rule (a factor, then a value), and before a trade (book,
then reason, matched to a fill on the next upload). The overview counts each rule, cost
and trade count first, and says "Not enough trades yet" until the number stated at the
start.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api.routes_consent import has_diagnosis_consent, trader_today
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.rules import adherence as A
from services.production.rules import chips, rule_adherence

router = APIRouter()

EXPIRED = "Form expired. Reload the page and try again."

RETURNS_TO: frozenset[str] = frozenset(SM.hero_href(h.key) for h in SM.HEROES)
"""The screens that lead to Set a rule and take him back once he saves: each hero screen's
"Set this as my rule". Nothing else is gone back to, so the address can't send him off Scope."""

HERO_OF: dict[str, str] = {SM.hero_href(h.key): h.key for h in SM.HEROES}
"""Each screen RETURNS_TO lists, by its address: its hero key, which a rule saved from it keeps."""

STANDING = "standing"
"""The screen a rule set from the Rules page keeps."""

FACT = "fact:"
"""What a rule saved from a fact page's button keeps before the fact's key."""

JUST_SET = "set"
"""The ``rule`` query value saving adds to the screen it returns to, for its one line."""


def _signed_in(request: Request, sess):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


def _rules(sess, trader) -> list[A.Rule]:
    rows = sess.scalars(
        select(m.RuleDeclaration).where(
            m.RuleDeclaration.trader_id == trader.id, m.RuleDeclaration.factor.is_not(None)
        )
    ).all()
    return [
        A.Rule(r.id, r.factor, r.value, r.declared_at, r.applies_from, r.applies_to, rule_words(r))
        for r in rows
    ]


def rule_words(r) -> str:
    """The rule's words, worked out from its kind and value each time it is shown, so a rule saved
    before a fix to the words reads as the rule says now ("At most 1 trade in a day").
    The row keeps the words it was saved with; a kind the chips no longer hold reads as stored."""
    f = chips.FACTORS.get(r.factor)
    if f is None or r.value is None:
        return r.text
    return f.words(r.value)


def _back(back: str | None) -> str | None:
    """The screen to return to, when it is one RETURNS_TO lists; anything else is ignored."""
    return back if back in RETURNS_TO else None


def _fact(fact: str | None) -> str | None:
    """The fact page he came from, when its button is one chips.FACT_KINDS lists; else none."""
    return fact if fact in chips.FACT_KINDS else None


def _kinds(back: str | None, fact: str | None) -> tuple[str, ...]:
    """The kinds of rule of the screen he came from, shown first; none from the Rules page."""
    if back is not None:
        return chips.HERO_KINDS.get(HERO_OF[back], ())
    if fact is not None:
        return chips.FACT_KINDS[fact]
    return ()


def _screen(back: str | None, fact: str | None) -> str:
    """What a saved rule keeps of where it was set: the hero key, the fact, or "standing"."""
    if back is not None:
        return HERO_OF[back]
    if fact is not None:
        return FACT + fact
    return STANDING


def from_screen(sess, trader, screen: str) -> set[int]:
    """The ids of his rules saved from this screen."""
    return set(
        sess.scalars(
            select(m.RuleDeclaration.id).where(
                m.RuleDeclaration.trader_id == trader.id, m.RuleDeclaration.screen == screen
            )
        )
    )


def counted(sess, trader):
    """His rules, each with the trades it governed, counted over his whole record: the Rules
    page's counts, and a hero screen's. Returns (counts, trips, import, charges per trade)."""
    declared = _rules(sess, trader)
    trips, imp = loader.load_for(sess, trader)
    fees = _fees(sess, imp)
    return A.count(declared, trips, fees), trips, imp, fees


def _fees(sess, imp) -> dict[str, Decimal] | None:
    """Charges per trade as the report reads trades, when his file carries them."""
    if imp is None or not imp.fees_available:
        return None
    out: dict[str, Decimal] = defaultdict(Decimal)
    for row in sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)):
        out[row.position_id or row.trip_id] += row.fees or Decimal(0)
    return dict(out)


def _declare(sess, trader, factor: str, value: int, screen: str) -> None:
    today = trader_today().isoformat()
    f = chips.FACTORS[factor]
    sess.add(
        m.RuleDeclaration(
            trader_id=trader.id,
            text=f.words(value),
            declared_at=datetime.now(UTC),
            factor=factor,
            value=value,
            applies_from=today,
            applies_to=today if screen == "before_session" else None,
            screen=screen,
        )
    )
    sess.commit()


def _chip(factor: str, value: str) -> int | None:
    """The chip's value, if it is one the lists hold; anything else is refused."""
    f = chips.FACTORS.get(factor)
    if f is None or not value.isdigit() or int(value) not in f.values:
        return None
    return int(value)


@router.get("/rules", response_class=HTMLResponse)
def rules(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        counts, trips, imp, fees = counted(sess, trader)
        # Charges we calculated are known too: the "no charges" line retires, as elsewhere.
        fees_known = fees is not None or charge_record.known(sess, imp)
        notes = sess.scalars(
            select(m.PreTradeNote).where(m.PreTradeNote.trader_id == trader.id)
        ).all()
    matched = A.match_notes(list(notes), trips, book_of=mx.trade_book)
    return page(
        request,
        "rules.html",
        title="Rules you set",
        counts=counts,
        verdict_at=A.VERDICT_AT,
        notes=len(notes),
        notes_matched=len(matched),
        fees_known=fees_known,
    )


@router.get("/rules/today", response_class=HTMLResponse)
def before_session(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        today = trader_today().isoformat()
        set_today = {}
        for r in sorted(_rules(sess, trader), key=lambda r: (r.declared_at, r.id)):
            if r.applies_from == today and r.applies_to == today:
                set_today[r.factor] = r
        trips, _imp = loader.load_for(sess, trader)
    # What the wins-and-losses page says each book under break-even would take: shown, never
    # acted on. Nothing below it is chosen, marked or ordered by it.
    carry = SF.carry_card(mx.math_by_book(mx.same_day_trips(trips)))
    return page(
        request,
        "rules_today.html",
        title="Before the session",
        factors=[chips.FACTORS[k] for k in chips.BEFORE_SESSION],
        set_today=set_today,
        carry=carry,
    )


@router.post("/rules/today")
def before_session_set(
    request: Request, factor: str = Form(""), value: str = Form(""), csrf_token: str = Form(None)
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    chip = _chip(factor, value) if factor in chips.BEFORE_SESSION else None
    if chip is None:
        return HTMLResponse("That is not one of the choices.", status_code=400)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        _declare(sess, trader, factor, chip, "before_session")
    return RedirectResponse("/rules/today", status_code=303)


@router.get("/rules/set", response_class=HTMLResponse)
def standing(
    request: Request, factor: str | None = None, back: str | None = None, fact: str | None = None
):
    with make_session(request.app.state.engine) as sess:
        _trader, away = _signed_in(request, sess)
        if away:
            return away
    chosen = chips.FACTORS.get(factor) if factor else None
    back = _back(back)
    fact = None if back else _fact(fact)
    # The kind follows the screen (ruling (b), 20 Dec 2026): its own kinds first, each with its
    # chips as the lists hold them and none chosen; every other kind after, all alike.
    own = [chips.FACTORS[k] for k in _kinds(back, fact)]
    return page(
        request,
        "rules_set.html",
        title="Set a rule",
        factors=list(chips.FACTORS.values()),
        own=own,
        others=[f for f in chips.FACTORS.values() if f not in own],
        chosen=chosen,
        back=back,
        fact=fact,
    )


@router.post("/rules/set")
def standing_set(
    request: Request,
    factor: str = Form(""),
    value: str = Form(""),
    back: str = Form(""),
    fact: str = Form(""),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    chip = _chip(factor, value)
    if chip is None:
        return HTMLResponse("That is not one of the choices.", status_code=400)
    to = _back(back)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        # The same rule as from the Rules page, with the screen it was set from kept on it.
        _declare(sess, trader, factor, chip, _screen(to, None if to else _fact(fact)))
    if to is None:
        return RedirectResponse("/rules", status_code=303)
    # The same rule as from the Rules page; only where he lands differs: back on the screen
    # he came from, at its rules, which say once that Scope counts it from today.
    return RedirectResponse(f"{to}?rule={JUST_SET}#hero-rules", status_code=303)


def _books(trips) -> list[str]:
    return sorted({mx.trade_book(t) for t in trips}) + [chips.OTHER_BOOK]


@router.get("/rules/click", response_class=HTMLResponse)
def before_click(request: Request, book: str | None = None):
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        trips, _imp = loader.load_for(sess, trader)
    books = _books(trips)
    return page(
        request,
        "rules_click.html",
        title="Before a trade",
        books=books,
        book=book if book in books else None,
        reasons=chips.REASONS,
        noted=None,
    )


@router.post("/rules/click", response_class=HTMLResponse)
def before_click_note(
    request: Request, book: str = Form(""), reason: str = Form(""), csrf_token: str = Form(None)
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        trips, imp = loader.load_for(sess, trader)
        books = _books(trips)
        if book not in books or reason not in chips.REASONS:
            return HTMLResponse("That is not one of the choices.", status_code=400)
        sess.add(
            m.PreTradeNote(
                trader_id=trader.id, book=book, reason=reason, entered_at=datetime.now(UTC)
            )
        )
        sess.commit()
        fees = _fees(sess, imp)
    in_book = [t for t in trips if book == chips.OTHER_BOOK or mx.trade_book(t) == book]
    paid = [fees[t.trip_id] for t in in_book if fees and t.trip_id in fees]
    record = {
        "trades": len(in_book),
        "won": sum(t.is_win for t in in_book),
        "cost": (sum(paid, Decimal(0)) / len(paid)) if paid else None,
    }
    return page(
        request,
        "rules_click.html",
        title="Before a trade",
        books=books,
        book=book,
        reasons=chips.REASONS,
        noted={"book": book, "reason": reason, **record},
    )


def adherence_of(sess, trader, trips) -> rule_adherence.Adherence:
    """His rules against his whole record, each trade at the net every page prints for it. The
    page and the trade list it opens both read this, so a figure opens exactly what it counted."""
    return rule_adherence.reckon(_rules(sess, trader), trips, SM.trade_nets(trips))


@router.get("/rules/kept", response_class=HTMLResponse)
def adherence_page(request: Request):
    """Rule adherence and P&L on rule breaches, from his own rules (definitions_v1.md 12)."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        trips, imp = loader.load_for(sess, trader)
        d = adherence_of(sess, trader, trips)
        # The report's own test for "after charges": his file carries them or Scope worked them
        # out; otherwise the report's "before charges" wording.
        after_charges = _fees(sess, imp) is not None or charge_record.calculated(sess, imp)
    return page(
        request,
        "rules_adherence.html",
        title="Rule adherence and P&L on rule breaches",
        d=d,
        minimum=rule_adherence.MINIMUM,
        after_charges=after_charges,
        governed_href=SM.see_all_href("risk", rules="governed") if d.governed else None,
    )
