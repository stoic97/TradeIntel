"""Home's Recently row: your last session and your last 30 trading days.

Your last session is his latest trading day in the file, said in 2 or 3 plain facts picked by a
fixed priority from sentences that hold, with a timeline of its trades by the time he opened them
and his own note for the day when he wrote one. Your last 30 trading days puts four figures beside
the same four over all time. No advice: what he did, never what he should do.

Every rupee total is read through ``scope_map.printed_sum`` (each trade's one printed figure,
added up), so the session's result is its day page's total to the rupee. Per trade is an
average, not a total: the exact result over the trades, rounded once. The words are the ones
signed for this row (D9); nothing here is worded anywhere else.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from markupsafe import Markup
from sqlalchemy import select

from services.production.api import formatting, heroes, week_card
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.ctr.adapters import units
from services.production.db import models as m
from services.production.journal import fields
from services.production.mirror import metrics as mx

TENTH = Decimal("0.1")
LATELY_DAYS = 30
"""Your last 30 trading days is shown from this many trading days in his file."""
QUICK_BACK = 5 * 60
"""Seconds: a loss then the next trade within this gap is said ("N minutes later")."""
SHOWN = 3
"""Sentences said about the last session, at most."""


# ---------- Your last session ----------


def _money(value: Decimal, tone: str | None = None, signed: bool = True) -> Markup:
    return Markup('<span class="num num--{}">{}</span>').format(
        tone or formatting.tone(value), formatting.rupees(value, signed=signed)
    )


def _mins(seconds: float) -> int:
    return max(int(seconds // 60), 0)


def usual_per_day(trips) -> int:
    """Trades on his middle trading day (the lower middle of an even count)."""
    per: dict[str, int] = defaultdict(int)
    for t in trips:
        per[t.trading_day] += 1
    counts = sorted(per.values())
    return counts[(len(counts) - 1) // 2] if counts else 0


def _head(ts, nets) -> Markup:
    """ "N trades, ₹X." and, when any were, "N of them in the first 30 minutes." """
    first30 = sum(1 for t in ts if (TL.opening(t, {}) or (None, ""))[1] == "first-30")
    said = Markup("{} {}, {}.").format(
        formatting.count(len(ts)), units.noun(len(ts)), _money(SM.printed_sum(ts, nets))
    )
    if first30:
        said += Markup(" {} of them in the first 30 minutes.").format(formatting.count(first30))
    return said


def _quick_back(ts, nets) -> Markup | None:
    """A loss, then the next trade opened within QUICK_BACK of closing it: the first such pair."""
    for a, b in zip(ts, ts[1:], strict=False):
        gap = (b.entry_ts - a.exit_ts).total_seconds()
        if nets[a.trip_id] < 0 and 0 <= gap <= QUICK_BACK:
            when = "Your first trade" if a is ts[0] else f"Your trade at {a.entry_ts:%H:%M}"
            mins = _mins(gap)
            later = (
                "within a minute"
                if mins == 0
                else f"{mins} {'minute' if mins == 1 else 'minutes'} later"
            )
            return Markup("{} lost {}; you took the next one {}.").format(
                when, _money(-nets[a.trip_id], "loss", signed=False), later
            )
    return None


def _bigger_after_loss(ts, nets) -> str | None:
    """A loss, and the next trade in more lots than it: the first such pair."""
    for a, b in zip(ts, ts[1:], strict=False):
        if nets[a.trip_id] < 0 and mx.in_lots(a) and mx.in_lots(b) and b.lots > a.lots:
            return (
                f"After a loss at {a.entry_ts:%H:%M}, your next trade was "
                f"{formatting.count(b.lots)} lots against {formatting.count(a.lots)}."
            )
    return None


def _against_usual(ts, usual: int) -> str | None:
    if not usual or len(ts) == usual:
        return None
    return (
        f"{formatting.count(len(ts))} {units.noun(len(ts))} against your usual "
        f"{formatting.count(usual)}."
    )


def _stopped(ts, nets) -> str:
    last = nets[ts[-1].trip_id]
    how = "win" if last > 0 else "loss" if last < 0 else "level trade"
    return f"You stopped after a {how}."


def sentences(ts, nets, usual: int) -> list:
    """The day's sentences that hold, in the fixed priority, at most SHOWN of them: the day's
    trades and result first, then a loss and a quick re-entry, a bigger size after a loss, the
    count against his usual, and how he stopped."""
    if not ts:
        return []
    said = [
        _head(ts, nets),
        _quick_back(ts, nets),
        _bigger_after_loss(ts, nets),
        _against_usual(ts, usual),
        _stopped(ts, nets),
    ]
    return [s for s in said if s is not None][:SHOWN]


def _timeline(ts, nets) -> dict:
    """The session's clock: its exchange session open to close (MCX day and evening as one),
    widened to his own first entry and last same-day exit, with a dot per trade by entry time."""
    lo = min(t.entry_ts for t in ts)
    hi = max(
        [t.entry_ts for t in ts] + [t.exit_ts for t in ts if t.exit_ts.date() == t.entry_ts.date()]
    )
    session = heroes._sessions({t.symbol for t in ts})
    if session:
        open_, close_ = min(x[1] for x in session), max(x[2] for x in session)
        lo = min(lo, datetime.combine(lo.date(), open_, lo.tzinfo))
        hi = max(hi, datetime.combine(lo.date(), close_, lo.tzinfo))
    span = (hi - lo).total_seconds() or 1.0
    top = max((abs(nets[t.trip_id]) for t in ts), default=Decimal(1)) or Decimal(1)
    few = len(ts) <= 2
    dots = [
        {
            "x": round((t.entry_ts - lo).total_seconds() / span * 100, 2),
            "r": round(4 + float(abs(nets[t.trip_id]) / top) * 6, 1),
            "tone": formatting.tone(nets[t.trip_id]),
            "title": f"{t.entry_ts:%H:%M} · {t.symbol} · {formatting.rupees(nets[t.trip_id])}",
            "label": f"{t.entry_ts:%H:%M} · {formatting.rupees(nets[t.trip_id])}" if few else None,
        }
        for t in ts
    ]
    return {"dots": dots, "from": f"{lo:%H:%M}", "to": f"{hi:%H:%M}" if hi != lo else None}


def last_session(trips, nets) -> dict | None:
    """His latest trading day as a short factual recap and a timeline. None with no trades."""
    if not trips:
        return None
    day = max(t.trading_day for t in trips)
    ts = sorted((t for t in trips if t.trading_day == day), key=lambda t: (t.entry_ts, t.trip_id))
    d = date.fromisoformat(day)
    return {
        "day": day,
        "words": f"{d:%a} {formatting.day(day)}",
        "lines": sentences(ts, nets, usual_per_day(trips)),
        "net": SM.printed_sum(ts, nets),
        "thin": len(ts) <= 2,
        "href": f"/mirror/day/{day}",
        **_timeline(ts, nets),
    }


def session_journal(sess, trader, day: str) -> tuple[str, str | None]:
    """The Journal of that day (its newest version) and the note he wrote on it, if any."""
    journal = sess.scalars(
        select(m.Journal)
        .where(
            m.Journal.trader_id == trader.id,
            m.Journal.period_start == day,
            m.Journal.period_end == day,
        )
        .order_by(m.Journal.id.desc())
    ).first()
    if journal is None:
        return "/journals", None
    note = fields.current(sess, journal=journal, field="note", trip_id=None)
    return f"/journals/{journal.id}", (note.value or None) if note is not None else None


# ---------- Your last 30 trading days ----------


def _way(now, then) -> str | None:
    if now is None or then is None or now == then:
        return None
    return "up" if now > then else "down"


def lately(trips, nets) -> dict | None:
    """Your last 30 trading days against all time: batting average, per trade, trades a day (the
    middle day) and net P&L (each trade as printed), every one over same-day trades only, on the
    KPIs' basis (``mx.same_day_trips``, every trade when none closed the day it opened). A
    position held past its day is in none of them, and the 30 days are the last 30 with a
    same-day trade. None under 30 such days.

    Every cell opens the trades list over the same trading days (``trade_list.range_href``),
    filtered to the same-day trades when some trade in the range was held past its day, so the
    list heads itself with the cell's own trades."""
    same = mx.same_day_trips(trips) or trips
    days = sorted({t.trading_day for t in same})
    if len(days) < LATELY_DAYS:
        return None
    cut, last = days[-LATELY_DAYS], days[-1]
    recent = [t for t in same if t.trading_day >= cut]
    spanned = [t for t in trips if cut <= t.trading_day <= last]
    only = {"same_day": "yes"} if len(recent) < len(spanned) else {}

    def rate(ts):
        return mx.strike_rate(ts).rate_percent if mx.rate_has_enough(ts) else None

    def per(ts):
        # The exact result over the trades, rounded once: never the printed sum rounded again.
        return formatting.nearest_rupee(mx.period_result(t.net for t in ts) / len(ts))

    r_now, r_all = rate(recent), rate(same)
    p_now, p_all = per(recent), per(same)
    d_now, d_all = usual_per_day(recent), usual_per_day(same)
    top = max(abs(p_now), abs(p_all))
    href = TL.range_href(cut, last, **only)
    return {
        "from": cut,
        "to": last,
        "href": href,
        "rate_href": href,
        "rate": (r_now, r_all, _way(r_now, r_all)),
        "per": (p_now, p_all, _way(p_now, p_all)),
        "day": (d_now, d_all, _way(d_now, d_all)),
        "net": SM.printed_sum(recent, nets),
        "trades": len(recent),
        "rate_bars": (r_now, r_all) if r_now is not None and r_all is not None else None,
        "per_bars": tuple((abs(v) / top * 100).quantize(TENTH) for v in (p_now, p_all))
        if top
        else None,
    }


# ---------- Your week › ----------


def week_href(card: week_card.Card | None) -> str | None:
    """Where "Your week ›" opens: the weekly review page, on the week just closed. None when the
    card would not show."""
    return "/week" if card is not None else None


def context(sess, trader, trips, nets, week: week_card.Card | None) -> dict:
    """Everything the Recently row draws; the template computes nothing."""
    session = last_session(trips, nets)
    journal, note = (
        session_journal(sess, trader, session["day"]) if session else ("/journals", None)
    )
    return {
        "session": session,
        "session_journal": journal,
        "session_note": note,
        "lately": lately(trips, nets),
        "file_end": max(t.exit_ts.date() for t in trips).isoformat() if trips else None,
        "week_href": week_href(week),
    }
