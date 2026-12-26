"""Rules he sets by tapping, and whether he kept them (TICKET-922).

**His rules, our counting, never our suggestion.** These screens record what he chose,
when he chose it, and what happened after. They never propose a rule, rank one, choose a
chip in advance, or call a rule good; every chip is shown alike, in the order
``rules.chips`` lists it. Every input is a tap: a button carrying a chip's value, never
a text box. A chip the lists don't hold is refused.

A rule is never edited. Tapping again sets a newer one, which governs only the trades
opened after it (``rules.adherence``), so a rule a trade was matched to can't change.

Three screens, cheapest first: before the session (today's limit, most trades, what
would make me stop; once the session has closed, the next trading day's), a standing rule
(a factor, then a value), and before a trade (book, then reason, matched to a fill on the next
upload).

"Your rules" (``/rules``) is one story: the broker he reads from as one line, the
challenge in Home's blue hero (an offer to start one, or the one running), then "Does keeping it
pay?" beside a card of his rules, his notes before a trade once he has one, quiet links to
the pages the tab once held (before the session, rule adherence in full, before a trade), and his
earlier rules, folded at the foot. One day
(``?day=``, Home's rules line) is drawn when it is asked for. Every count is read from the module
that counts it for its own page (``rules.your_rules`` over ``rules.adherence``,
``rule_adherence``, the challenge), never worked out twice. A break is said once, on its day;
nothing counts days since one. Keep or pause is a row of its own (``rule_choice``): a rule row
is never updated.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.api import formatting
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api.routes_consent import has_diagnosis_consent, trader_now, trader_today
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import periods as journal_periods
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.rules import adherence as A
from services.production.rules import challenge as C
from services.production.rules import chips, rule_adherence
from services.production.rules import your_rules as YR
from services.shared.schemas import scope_v1 as schema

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


def _rules(sess, trader, *, paused: bool = True) -> list[A.Rule]:
    """His rules as they count. A rule he paused is read with the day he paused it as its
    ``applies_to`` (its row is never updated, so the pause is its own row); ``paused=False``
    reads the rows as they were saved."""
    rows = sess.scalars(
        select(m.RuleDeclaration).where(
            m.RuleDeclaration.trader_id == trader.id, m.RuleDeclaration.factor.is_not(None)
        )
    ).all()
    ends = _paused_on(sess, trader) if paused else {}
    out = []
    for r in rows:
        to = r.applies_to
        if r.id in ends:
            to = ends[r.id] if to is None else min(to, ends[r.id])
        out.append(
            A.Rule(r.id, r.factor, r.value, r.declared_at, r.applies_from, to, rule_words(r))
        )
    return out


PAUSE, KEEP = "pause", "keep"
CHOICES = (KEEP, PAUSE)
CHOICE_PAGES = ("/rules", "/week")  # the pages a keep or pause goes back to


def _paused_on(sess, trader) -> dict[int, str]:
    """The first day he paused each rule he paused: that day ends it."""
    out: dict[int, str] = {}
    for rule_id, day in sess.execute(
        select(m.RuleChoice.rule_id, m.RuleChoice.on_day).where(
            m.RuleChoice.trader_id == trader.id, m.RuleChoice.choice == PAUSE
        )
    ):
        out[rule_id] = min(out.get(rule_id, day), day)
    return out


def _kept_on(sess, trader) -> dict[int, str]:
    """The last day he chose to keep each rule: the card asks again only from the days after."""
    out: dict[int, str] = {}
    for rule_id, day in sess.execute(
        select(m.RuleChoice.rule_id, m.RuleChoice.on_day).where(
            m.RuleChoice.trader_id == trader.id, m.RuleChoice.choice == KEEP
        )
    ):
        out[rule_id] = max(out.get(rule_id, day), day)
    return out


def rule_words(r) -> str:
    """A saved rule's one name (``chips.name``), worked out from its kind and value each time it is
    shown; the row keeps the words it was saved with, read only for a kind the chips no longer
    hold."""
    return chips.name(r.factor, r.value, r.text)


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


def _declare(
    sess,
    trader,
    factor: str,
    value: int,
    screen: str,
    *,
    only_on: str | None = None,
    commit: bool = True,
) -> m.RuleDeclaration:
    """Save a rule as Set a rule saves it: from today on, or for the one day ``only_on``.
    ``commit=False`` leaves it in the session (its id flushed), for a caller that saves more in
    the same request (the one-tap challenge start)."""
    f = chips.FACTORS[factor]
    row = m.RuleDeclaration(
        trader_id=trader.id,
        text=f.words(value),
        declared_at=datetime.now(UTC),
        factor=factor,
        value=value,
        applies_from=only_on or trader_today().isoformat(),
        applies_to=only_on,
        screen=screen,
    )
    sess.add(row)
    if commit:
        sess.commit()
    else:
        sess.flush()
    return row


def in_force(sess, trader, factor: str, value: int) -> int | None:
    """The id of a standing rule of his of this kind and value that is in force with no end
    (never paused, no last day), so a one-tap start reuses it instead of saving it twice."""
    return next(
        (
            r.id
            for r in sorted(_rules(sess, trader), key=lambda r: r.id)
            if r.factor == factor and r.value == value and r.applies_to is None
        ),
        None,
    )


def _chip(factor: str, value: str) -> int | None:
    """The chip's value, if it is one the lists hold; anything else is refused."""
    f = chips.FACTORS.get(factor)
    if f is None or not value.isdigit() or int(value) not in f.values:
        return None
    return int(value)


@router.get("/rules", response_class=HTMLResponse)
def rules(request: Request, day: str | None = None, focus: str | None = None):
    """Your rules, one story: the broker line, the challenge hero, "Does keeping it pay?" beside
    his rules, his notes before a trade, and the quiet links; the day asked for, when one is."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        hub = _hub(request, sess, trader, _day(day), focus if focus in chips.FACTORS else None)
    return page(
        request,
        "rules.html",
        title="Your rules",
        body_class="hs-body",  # Home's wide page and Home's white cards
        account_chip=None,  # the broker is one line at the top, as on Home
        **hub,
    )


def _day(day: str | None) -> str | None:
    """The day asked for, when it is a date; anything else is today."""
    try:
        return date.fromisoformat(day).isoformat() if day else None
    except ValueError:
        return None


def _calendar(sess, trader):
    """His exchange's trading days, as the challenge reads them (routes_challenge._Calendar)."""
    from services.production.api.routes_challenge import _Calendar

    return _Calendar.at_start(sess, trader)


def _session_day(sess, trader, now: datetime) -> str:
    """The day Before the session is for: today until his exchange's session closes, else (or on
    a day it doesn't trade) its next trading day. A day past the exchange's calendar is read as
    the after-close sync reads it (``broker_sync.trading_day``): a weekday counts."""
    from services.production.api import broker_sync

    cal = _calendar(sess, trader)

    def trades_on(day: date) -> bool:
        known = cal.is_open(day)
        return broker_sync.trading_day(day) != broker_sync.CLOSED if known is None else known

    today = now.date()
    if trades_on(today) and now.time() < cal.closes():
        return today.isoformat()
    return C.days_from(today, 1, trades_on)[0].isoformat()


def _last_day(rule: A.Rule, replaced: datetime | None, last_file_day: str | None) -> str | None:
    """The last day a rule's card counts: his latest file's last day, or the day it ended."""
    ends = [d for d in (last_file_day, rule.applies_to) if d is not None]
    if replaced is not None:
        ends.append(replaced.astimezone(formatting.TRADER_ZONE).date().isoformat())
    return min(ends) if ends else None


def _cards(sess, trader, counts, trips, nets, fees_known: bool) -> tuple[list[dict], list[dict]]:
    """A card per standing rule in force, and each earlier rule (replaced, paused or for one day)
    with the period it counted: the same parts, so an old period stays readable."""
    cal = _calendar(sess, trader)
    last_file = max((t.trading_day for t in trips), default=None)
    kept_on = _kept_on(sess, trader)
    current, earlier = [], []
    for c in sorted(counts, key=lambda c: YR.order(c.rule)):
        end = _last_day(c.rule, c.replaced_at, last_file)
        days = YR.trading_days(c.rule.applies_from, end, cal.is_open) if end else []
        card = YR.card(c, days, nets)
        view = {
            "card": card,
            "kind": c.rule.factor,
            "from": _from_screen(sess, c.rule.id),
            "fees_known": fees_known,
            "verdict_at": A.VERDICT_AT,
        }
        if c.rule.applies_to is None and c.replaced_at is None:
            view["ask"] = YR.ask(card, kept_on.get(c.rule.id))
            current.append(view)
        else:
            # never before the day it was for: his file, or a newer limit, may come before it
            view["until"] = max(end or c.rule.applies_from, c.rule.applies_from)
            earlier.append(view)
    return current, earlier


def _from_screen(sess, rule_id: int) -> dict | None:
    """The hero screen a rule was set from, for its card's "From:"; None for any other."""
    screen = sess.scalar(select(m.RuleDeclaration.screen).where(m.RuleDeclaration.id == rule_id))
    hero = SM.HERO.get(screen or "")
    return {"href": SM.hero_href(hero.key), "title": hero.title} if hero else None


def _the_day(sess, trader, counts, trips, nets, day: str, today: str, governed) -> dict:
    """Today, or one day: each rule kept or broken (where, and by which trade), and the day's
    trades in time order with the rules each broke. Its Journal is his Journal of that one day,
    else the day's own page; a day with no trades has neither."""
    from services.production.api.routes_mirror import _journal_ids

    rules = [c.rule for c in counts]
    in_force = YR.in_force(rules, day) if day == today else None
    rows = YR.day_rows(counts, day, trips, in_force=in_force)
    broke = {g.trip_id: g.broke for g in governed}
    trades = YR.day_trades(trips, day)
    opened = _journal_ids(sess, trader, {day})
    return {
        "day": day,
        "is_today": day == today,
        "rows": [{"row": r} for r in rows],
        "trades": [
            {
                "n": i,
                "trade": t,
                "opened": t.entry_ts.strftime("%H:%M"),  # as adherence's Checked.opened says it
                "net": nets[t.trip_id],
                "broke": broke.get(t.trip_id, ()),
            }
            for i, t in enumerate(trades, start=1)
        ],
        "journal_href": _day_href(day, opened) if opened or trades else None,
    }


NOTES_SHOWN = 4
"""His newest notes before a trade on Your rules' Before a trade card."""


def _record_met(sess, trader, met: dict) -> None:
    """Each note his card pairs with a trade, stored once (adherence.NOTE_MET), so /admin can
    count notes that met a trade without reading a trade. Insert-only: a pairing once shown
    stays counted."""
    if not met:
        return
    stored = set(
        sess.scalars(
            select(m.AdherenceEvent.detail).where(
                m.AdherenceEvent.trader_id == trader.id,
                m.AdherenceEvent.detail.startswith(A.NOTE_MET),
            )
        )
    )
    fresh = [f"{A.NOTE_MET}{note_id}" for note_id in sorted(met)]
    fresh = [detail for detail in fresh if detail not in stored]
    if not fresh:
        return
    now = datetime.now(UTC)
    sess.add_all(
        m.AdherenceEvent(trader_id=trader.id, rule_declaration_id=None, observed_at=now, detail=d)
        for d in fresh
    )
    sess.commit()


def _notes(sess, trader, trips) -> dict | None:
    """Before a trade, once he has a note: how many he noted and how many met a trade, then his
    newest few, each its time, book and reason and the trade it met (adherence.met_trades: his
    next trade in that book within 30 minutes), opening that trade's day. Never a result beside
    his reason (ask, never score, 12 Nov): no net, no win and no rupee figure is read here."""
    notes = sess.scalars(
        select(m.PreTradeNote)
        .where(m.PreTradeNote.trader_id == trader.id)
        .order_by(m.PreTradeNote.entered_at.desc(), m.PreTradeNote.id.desc())
    ).all()
    if not notes:
        return None
    met = A.met_trades(list(notes), trips)
    _record_met(sess, trader, met)
    rows = []
    for note in notes[:NOTES_SHOWN]:
        at = note.entered_at.astimezone(formatting.TRADER_ZONE)  # his clock, as broker_chip
        trade = met.get(note.id)
        rows.append(
            {
                "when": f"{formatting.local_day(note.entered_at)}, {at:%H:%M}",
                "book": note.book,
                "reason": note.reason,
                "trade": {
                    "time": f"{trade.entry_ts:%H:%M}",  # as the day page lists it
                    "instrument": trade.instrument,
                    "href": f"/mirror/day/{trade.trading_day}",
                }
                if trade is not None
                else None,
            }
        )
    return {"noted": len(notes), "met": len(met), "rows": rows}


def _challenge_hero(sess, trader, view: dict) -> dict:
    """The challenge as the hero says it, running or done: its day, the tally (a day with no
    trades is said as such, never folded into kept), its rules by their one name, the day the
    next upload fills, and its days, each kept or broken day opening a page that shows that
    day's trades. Done: kept of the days he traded, and the next step in one tap (20 days after
    a run with no broken day, else 10 days and the number to beat). Counts only: never a grade,
    a score, a streak or a rupee figure. Every number the page prints is worked out here."""
    from services.production.api.routes_journal import days_that_show_trades
    from services.production.rules import challenge as C

    p = view["progress"]
    states = [d.state for d in p.days]
    kept, broken = states.count(C.KEPT), states.count(C.BROKEN)
    opened = days_that_show_trades(
        sess, trader, [d.day.isoformat() for d in p.days if d.state in (C.KEPT, C.BROKEN)]
    )
    running = view["running"]
    rules = [rp.rule for rp in p.rules]
    clean = not broken and kept > 0  # not broken once, on at least one day he traded
    return {
        "state": "running" if running else "done",
        "start": view["row"].start_day,
        "so_far": p.so_far,
        "length": p.length,
        "kept": kept,
        "broken": broken,
        "no_trades": states.count(C.NO_TRADES),
        "traded": kept + broken,
        "in_a_file": bool(p.so_far),
        "rules": [r.text for r in rules],
        "rule_ids": [r.id for r in rules],
        "next_day": p.next_day.isoformat() if p.next_day else None,
        "next_n": p.so_far + 1,
        # Until a day of it is in a file, the count line says when it starts, never "Day 0".
        "starts": (p.days[0].day.isoformat() if p.days else view["row"].start_day)
        if not p.so_far
        else None,
        "days": [
            {
                "day": d.day.isoformat(),
                "short": formatting.day(d.day.isoformat()).rsplit(" ", 1)[0],  # 02 Jan
                "state": d.state,
                "n": i,
                "href": _day_href(d.day.isoformat(), opened)
                if d.state in (C.KEPT, C.BROKEN)
                else None,
            }
            for i, d in enumerate(p.days, start=1)
        ],
        "not_broken": clean,
        "again_length": max(C.LENGTHS) if clean else min(C.LENGTHS),
        "add": ("second", "third")[len(rules) - 1] if len(rules) < C.MAX_RULES else None,
        "change_href": f"/rules/set?factor={rules[0].factor}" if rules else "/rules/set",
    }


def _day_href(day: str, opened: dict[str, int]) -> str:
    """A day's page: its Journal day where that page opens on the day's trades, else
    the day page, which always shows them ("a figure opens its evidence")."""
    return f"/journals/{opened[day]}" if day in opened else f"/mirror/day/{day}"


def _offers(request, sess, trader, trips, imp) -> list[dict]:
    """Up to three rules from his own findings: Home's focus options, one source
    (``home_habits.focus_options``), built from the same Start here group Home reads."""
    from services.production.api import home_groups as HG
    from services.production.api import home_habits as HH
    from services.production.api.routes_mirror import hero_groups, whole_record
    from services.production.ctr.intake import outcomes

    if not trips or imp is None or not outcomes.unit_of(imp).single_trades:
        return []
    ctx = whole_record(sess, trader, trips, imp)
    card = HG.start_here(hero_groups(request, trips, imp, ctx))
    return HH.focus_options(card, trips, HH.process_rows(trips))


def _rule_card(view: dict) -> dict:
    """A rule in force as "Your rules" lists it: its one name, the days he traded and kept it,
    and since when. No day strip and no after-the-line figure (Home's focus and the challenge
    draw days; "Broke it" on the pay card is that figure)."""
    card = view["card"]
    return {
        "view": view,  # for Trade by trade (_rule_card.trade_by_trade), as the card had it
        "id": card.rule.id,
        "kind": view["kind"],
        "name": card.rule.text,
        "kept": card.kept_days,
        "traded": card.traded_days,
        "since": card.since,
    }


EACH_AT = 10
"""Trades each side needs before "Does keeping it pay?" says "Each" and its answer, so a few
trades can't mislead him."""


def _ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th ... 11th, 12th, 13th, 21st."""
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _each(total: Decimal, trades: int) -> Decimal:
    """A side's total divided by its trades, to the whole rupee, half up."""
    return (total / trades).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def pay_card(d: rule_adherence.Adherence, in_force: list[A.Rule], after_charges: bool) -> dict:
    """The "Does keeping it pay?" card: the governed trades (definitions_v1.md 12) that kept
    every rule against those that broke at least one, each at the net every page prints. Each
    side's count
    and total; "Each" and the answer only once both sides have EACH_AT trades. The answer is the
    difference of the two "Each" figures as printed, so he can check it from the card. Never a
    cause: it says which side did better on average, nothing about why."""
    kept = [g for g in d.trades if g.kept]
    broke = [g for g in d.trades if not g.kept]
    ready = min(len(kept), len(broke)) >= EACH_AT
    gap = (
        _each(sum((g.net for g in kept), Decimal(0)), len(kept))
        - _each(sum((g.net for g in broke), Decimal(0)), len(broke))
        if ready
        else None
    )
    most = next((r for r in in_force if r.factor == "most_trades"), None)
    return {
        "kept": _side("kept", kept),
        "broke": _side("broke", broke),
        "ready": ready,
        "each_at": EACH_AT,
        "answer": None if gap is None else "better" if gap > 0 else "worse" if gap < 0 else "same",
        "gap": abs(gap) if gap is not None else None,
        "one": len(in_force) < 2,
        "example": {"nth": _ordinal(most.value + 1), "rule": most.text} if most else None,
        "after_charges": after_charges,
    }


def _side(name: str, rows: list[rule_adherence.Governed]) -> dict:
    """One side of the pay card: its trades, their total, each, and the list they open."""
    total = sum((g.net for g in rows), Decimal(0))
    return {
        "trades": len(rows),
        "total": total,
        "each": _each(total, len(rows)) if rows else None,
        "href": f"/rules/kept#{name}" if rows else None,
    }


def after_charges(sess, imp, fees: dict[str, Decimal] | None) -> bool:
    """The adherence page's test for "after charges": his file carries them (``fees``, from
    ``_fees``) or Scope worked them out; otherwise "before charges". Your rules' pay card and
    /rules/kept both ask it here, so the two never disagree."""
    return fees is not None or charge_record.calculated(sess, imp)


def _hub(request, sess, trader, day: str | None, focus: str | None = None) -> dict:
    from services.production.api import broker_chip, routes_challenge

    counts, trips, imp, fees = counted(sess, trader)
    # Charges we calculated are known too: the "no charges" line retires, as elsewhere.
    fees_known = fees is not None or charge_record.known(sess, imp)
    nets = SM.trade_nets(trips)
    whole = adherence_of(sess, trader, trips)
    today = trader_today().isoformat()
    current, earlier = _cards(sess, trader, counts, trips, nets, fees_known)
    row = routes_challenge._latest(sess, trader)
    shown = None
    # A running challenge, or one that ran its days (finished): a stopped one leaves the hero
    # to the start, as he chose to end it; the challenge page keeps its card.
    if row is not None and (row.ended_at is None or row.ended_how == "finished"):
        view = routes_challenge._view(sess, trader, row, trips)
        if view["running"] or view["row"].ended_how == "finished":
            shown = _challenge_hero(sess, trader, view)
    hero = shown or {
        "state": "start",
        "offers": _offers(request, sess, trader, trips, imp),
        "has_rule": bool(current),
        "chosen": focus,  # Home's "Make this my focus" (/rules?focus=<kind>): that option chosen
    }
    notes = _notes(sess, trader, trips)
    chip = broker_chip.chip_for(sess, trader)
    return {
        "chip": chip.shown if chip else None,
        "hero": hero,
        "cards": [_rule_card(v) for v in current],
        "the_day": _the_day(sess, trader, counts, trips, nets, day, today, whole.trades)
        if day
        else None,
        "whole": whole,
        "minimum": rule_adherence.MINIMUM,
        "governed_href": SM.see_all_href("risk", rules="governed") if whole.governed else None,
        "notes": notes,
        # his rules no longer in force (replaced, paused or for one day), folded at the foot
        "earlier": earlier,
        "pay": pay_card(whole, [v["card"].rule for v in current], after_charges(sess, imp, fees)),
    }


@router.post("/rules/choice")
def rule_choice(
    request: Request,
    rule: str = Form(""),
    choice: str = Form(""),
    csrf_token: str = Form(None),
    next: str = Form("/rules"),
):
    """Keep or pause one of his rules, from its card, the month's list or Your week. Pause ends it
    today. He goes back to the page he chose on: ``next`` only if it is exactly one of
    ``CHOICE_PAGES``, else the Rules page, so the form never sends him anywhere else."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse(EXPIRED, status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        mine = sess.scalar(
            select(m.RuleDeclaration.id).where(
                m.RuleDeclaration.trader_id == trader.id,
                m.RuleDeclaration.id == (int(rule) if rule.isdigit() else -1),
            )
        )
        if mine is None:
            raise HTTPException(status_code=404)
        if choice not in CHOICES:
            return HTMLResponse("That is not one of the choices.", status_code=400)
        sess.add(
            m.RuleChoice(
                trader_id=trader.id,
                rule_id=mine,
                choice=choice,
                on_day=trader_today().isoformat(),
                chosen_at=datetime.now(UTC),
            )
        )
        sess.commit()
    return RedirectResponse(next if next in CHOICE_PAGES else "/rules", status_code=303)


TRADES_TITLE = "Your rules: the trades"
WHICH = ("after", "kept")


def week_of(monday: str) -> tuple[str, str]:
    """A week of a rule's trading days, as Your week keys it: Monday to Sunday, so a trading
    day on a Saturday (a special session) sits in its week. Only days the exchange is open
    have trades, and the day strip reads the calendar."""
    return monday, (date.fromisoformat(monday) + timedelta(days=6)).isoformat()


@router.get("/rules/trades", response_class=HTMLResponse)
def rule_trades(request: Request, rule: str = "", which: str = "", week: str = ""):
    """The trades behind a rule card's figure: the trades after its line (``which=after``), or the
    trades on the days it was kept (``which=kept``). Each at the net every page prints. ``week``
    (a Monday, from Your week) keeps only that week's trading days, Monday to Sunday
    (``week_of``); anything that is not a date is ignored."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        counts, trips, _imp, _fees_by_trade = counted(sess, trader)
        chosen = next((c for c in counts if str(c.rule.id) == rule), None)
        if chosen is None or which not in WHICH:
            raise HTTPException(status_code=404)
        nets = SM.trade_nets(trips)
        if which == "after":
            ids = set(YR.after_the_line(chosen, nets).trip_ids)
        else:
            on = YR.card(chosen, [], nets).days_of(YR.KEPT)
            ids = {c.trip_id for c in chosen.trades if c.trading_day in on}
        monday = _day(week)
        days = None
        if monday is not None:
            days = week_of(monday)
            ids = {c.trip_id for c in chosen.trades if days[0] <= c.trading_day <= days[1]} & ids
    shown = sorted((t for t in trips if t.trip_id in ids), key=lambda t: (t.entry_ts, t.trip_id))
    return page(
        request,
        "rules_trades.html",
        title=TRADES_TITLE,
        rule=chosen.rule,
        which=which,
        week=days,
        trades=[
            {"trade": t, "opened": t.entry_ts.strftime("%H:%M"), "net": nets[t.trip_id]}
            for t in shown
        ],
        total=sum((nets[t.trip_id] for t in shown), Decimal(0)),
    )


def home_line(sess, trader, trips, imp) -> dict | None:
    """Home's one line after a session: his latest complete trading day (the Journal's own test,
    so a day whose session may still be open waits), each rule kept or broken. None before he has
    set a rule or before a day is complete."""
    rules = _rules(sess, trader)
    if not rules or not trips or imp is None:
        return None
    done = [
        p.period_start
        for p in journal_periods.periods_for(
            trips, unit=schema.JournalUnit.DAY, export_date=imp.export_date
        )
        if p.complete
    ]
    if not done:
        return None
    day = done[-1]
    counts = A.count(rules, trips)
    rows = YR.day_rows(counts, day, trips)
    line = YR.home_line(day, rows, len(YR.day_trades(trips, day)))
    return {
        "line": line,
        "href": f"/rules?day={day}#day",
    }


@router.get("/rules/today", response_class=HTMLResponse)
def before_session(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if away:
            return away
        now = trader_now()
        for_day = _session_day(sess, trader, now)
        already = {}
        for r in sorted(_rules(sess, trader, paused=False), key=lambda r: (r.declared_at, r.id)):
            if r.applies_from == for_day and r.applies_to == for_day:
                already[r.factor] = r
        trips, _imp = loader.load_for(sess, trader)
    # What the wins-and-losses page says each book under break-even would take: shown, never
    # acted on. Nothing below it is chosen, marked or ordered by it.
    carry = SF.carry_card(mx.math_by_book(mx.same_day_trips(trips)))
    return page(
        request,
        "rules_today.html",
        title="Before the session",
        factors=[chips.FACTORS[k] for k in chips.BEFORE_SESSION],
        for_day=None if for_day == now.date().isoformat() else for_day,
        already=already,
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
        # The day is worked out as he taps: a page left open past the close sets the next day's.
        day = _session_day(sess, trader, trader_now())
        _declare(sess, trader, factor, chip, "before_session", only_on=day)
    return RedirectResponse("/rules/today", status_code=303)


def _filled(chosen: chips.RuleFactor | None, value: str | None) -> int | None:
    """The value a link fills in on the kind it opens, when it is one of that kind's chips;
    anything else (no kind, a value the lists don't hold, not plain digits) is ignored."""
    if chosen is None or not value or not (value.isascii() and value.isdigit()):
        return None
    return int(value) if int(value) in chosen.values else None


@router.get("/rules/set", response_class=HTMLResponse)
def standing(
    request: Request,
    factor: str | None = None,
    back: str | None = None,
    fact: str | None = None,
    kind: str | None = None,
    value: str | None = None,
):
    """Set a rule. A link may name the kind (``factor``, or ``kind`` as Home's focus writes it)
    and a value: the kind opens with that value's chip filled in and the cursor on it, and he
    saves it, or another, with one tap. Saving is the same as without the value."""
    with make_session(request.app.state.engine) as sess:
        _trader, away = _signed_in(request, sess)
        if away:
            return away
    factor = factor or kind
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
        filled=_filled(chosen, value),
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
        after = after_charges(sess, imp, _fees(sess, imp))
    return page(
        request,
        "rules_adherence.html",
        title="Rule adherence and P&L on rule breaches",
        d=d,
        minimum=rule_adherence.MINIMUM,
        after_charges=after,
        governed_href=SM.see_all_href("risk", rules="governed") if d.governed else None,
    )
