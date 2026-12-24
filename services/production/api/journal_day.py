"""A Journal day as one story: its taps one at a time before the result, then the day.

The day's figures, questions and taps are the ones ``routes_journal.journal_context`` decides for
every Journal; this module only arranges them, in the order the page reads:

1. Until every question the day asks is answered or skipped, one question at a time ("Before you
   see how it ended", "{i} of {n}"), with the trade's time, instrument, side, lots and hold, and
   never its result (TICKET-915: the day's result waits for the taps).
2. Then the day: its result, shape and usual losing day; the turn after the second loss in a
   row; "How the day went", every trade in the order opened, marked only where it stood out.
3. Below: one line to his tracker and one button to the next day he hasn't looked back at.

Founder rulings kept here: ask, never score (12 Nov 2026), so only the answers ``fields.COUNTED``
names stand beside a trade's result; taps only; three taps a day at most (journal/taps.py,
unchanged here); nothing that Home's "Your last session" already shows.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from services.production.db import models as m
from services.production.journal import fields
from services.production.journal import generate as gen
from services.production.mirror import metrics as mx

SHOWN = 6
"""Trades the timeline shows before the rest fold under "All {n} trades" (gate 3)."""

FAST_SECONDS = 120
""""Back in within 2 min": a wait from the last close shorter than this."""

QUIET_WAIT_SECONDS = 600
"""A wait this long or longer is not marked on its trade: it did not stand out."""

TRACKER_STARTS = 10
"""Answers to "How did it end?" before the tracker's share shows; below it, how many more."""

TRACKER_RECENT_DAYS = 10
"""The tracker's share reads his last ten days answered."""

PLAN = frozenset({"stop", "target"})
"""The "How did it end?" answers that mean the trade ended by his plan."""

ENDED = frozenset({"stop", "target", "closed"})
"""The "How did it end?" answers the tracker's share counts (not expiry, not don't remember)."""


def steps(ctx: dict) -> list[dict]:
    """The day's taps in the page's order: the pay question, the day's question, then the cards'
    (journal/taps.py picked them, three at most). "Do you remember this day?" is the door before
    them and not one of the three, so it is a step of its own that counts nothing."""
    if ctx["ask_first"]:
        return [{"kind": "remember", "done": False}]
    out: list[dict] = []
    if ctx["ask_wtp"]:
        out.append({"kind": "wtp", "text": ctx["wtp_question"], "done": False})
    for q in ctx["day_questions"]:
        out.append(
            {"kind": "day", "key": q.key, "text": q.text, "done": q.key in ctx["day_latest"]}
        )
    for row in [*ctx["rows"], *ctx["rest_rows"]]:
        card = ctx["cards"][row["trip_id"]]
        for name in card["asks"]:
            question, choices = ctx["choice_prompts"][name]
            out.append(
                {
                    "kind": "card",
                    "name": name,
                    "trip_id": row["trip_id"],
                    "text": question,
                    "choices": choices,
                    "trade": row["trade"],
                    "done": ctx["answers"][row["trip_id"]][name] is not None,
                }
            )
    return out


def taps_left(request, sess, trader: m.Trader, journal: m.Journal) -> int:
    """How many of the day's taps are still to answer: 0 once he has looked back at it, so its
    page opens straight to the story. Read without writing: the Journal is not marked opened
    and the pay question settles nowhere."""
    from services.production.api.routes_journal import journal_context

    ctx = journal_context(request, sess, trader, journal, read_only=True)
    return sum(1 for step in steps(ctx) if not step["done"])


def tag(d) -> dict:
    """One decision as its trade's mark (journal/decisions.py's labels, in the timeline's words)."""
    if d.label == "wait":
        kind = "fast" if d.seconds < FAST_SECONDS else "wait"
        return {"kind": kind, "seconds": d.seconds, "minutes": d.seconds // 60}
    if d.label in ("larger", "smaller"):
        return {"kind": d.label, "lots": d.lots, "before": d.before}
    return {"kind": d.label}


def pattern(decision_lines: list[dict], n_trades: int) -> tuple[dict[str, int], set[str]]:
    """The day's counts for the chips, and the labels no trade is marked with: the same side and
    the same size never stand out, and "closed within 5 min" is said once in the chips when it
    is most of the day."""
    all_d = [d for line in decision_lines for d in line["decisions"]]
    counts = {
        "other_way": sum(1 for d in all_d if d.label == "other_way"),
        "fast": sum(1 for d in all_d if d.label == "wait" and d.seconds < FAST_SECONDS),
        "larger": sum(1 for d in all_d if d.label == "larger"),
        "quick": sum(1 for d in all_d if d.label == "quick"),
    }
    quiet = {"same_way", "same_size"}
    if counts["quick"] * 2 > max(n_trades, 1):
        quiet.add("quick")
    return counts, quiet


def bars(usual) -> dict | None:
    """ "This day" beside "Your usual losing day": each as a loss, and each bar's width in per
    cent of the longer one."""
    if usual is None:
        return None
    this, typical = abs(usual.this_day), abs(usual.median)
    big = max(this, typical)
    return {
        "this": -this,
        "usual": -typical,
        "this_w": int(this * 100 / big) if big else 0,
        "usual_w": int(typical * 100 / big) if big else 0,
        "days": usual.days,
    }


def minute_before(reading: dict | None) -> dict | None:
    """The card's minute-before reading (before_clicked) as the timeline writes it: a whole move
    as a count ("1 point"), a part move with two decimals ("6.50 points")."""
    if not reading:
        return None
    n = reading["points"]
    return {**reading, "n": n, "whole": n == int(n), "n_int": int(n)}


def tracker_line(record: list[mx.Trip], given: dict[str, dict[str, str]]) -> dict:
    """The one line to his tracker: how many more "How did it end?" answers it needs, or the
    share of his trades that ended by his plan over his last ten days answered.

    A small local stand-in for the tracker's own module (journal/tracker.py, the tracker ticket);
    this page reads it through this one call, which switches to that module once it is on main."""
    by_id = {t.trip_id: t for t in record}
    ended = [
        (by_id[k], v["exit_how"])
        for k, v in given.items()
        if k in by_id and v.get("exit_how") in ENDED
    ]
    need = max(0, TRACKER_STARTS - len(ended))
    if need:
        return {"need": need, "share": None}
    recent = set(sorted({t.trading_day for t, _ in ended})[-TRACKER_RECENT_DAYS:])
    xs = [how for t, how in ended if t.trading_day in recent]
    return {"need": 0, "share": round(100 * sum(1 for how in xs if how in PLAN) / len(xs))}


def next_due(sess, trader: m.Trader, journal: m.Journal, record: list[mx.Trip]) -> m.Journal | None:
    """The newest day he hasn't looked back at (no answer on any of its trades), other than this
    one."""
    given = fields.answers_by_trip(sess, trader)
    tapped = {t.trading_day for t in record if t.trip_id in given}
    return next(
        (
            j
            for j in gen.newest_first(sess, trader=trader)
            if j.period_start == j.period_end
            and j.period_start not in tapped
            and j.id != journal.id
        ),
        None,
    )


def story(sess, trader: m.Trader, ctx: dict) -> dict:
    """The day page's context: ``ctx`` (journal_context) with the story arranged from it."""
    journal = ctx["journal"]
    record = ctx["record"]
    rows = [*ctx["rows"], *ctx["rest_rows"]]

    the_steps = steps(ctx)
    current = next((i for i, s in enumerate(the_steps) if not s["done"]), None)
    revealed = ctx["skipped"] or (not ctx["ask_first"] and current is None)

    # Every trade in the order he opened it, with the card's own figure (one figure per trade).
    at = {trip_id: i for i, trip_id in enumerate(ctx["opened_order"])}
    ordered = sorted(rows, key=lambda r: at.get(r["trip_id"], len(at)))
    counts, quiet = pattern(ctx["decision_lines"], len(rows))
    tags: dict[str, list[dict]] = {}
    for line in ctx["decision_lines"]:
        tags.setdefault(line["trip_id"], []).extend(
            tag(d)
            for d in line["decisions"]
            if d.label not in quiet and not (d.label == "wait" and d.seconds >= QUIET_WAIT_SECONDS)
        )
    # Ask, never score: beside a result stands only an answer fields.COUNTED names.
    counted = {name: dict(fields.CHOICES[name]) for name in fields.COUNTED}
    timeline = []
    for r in ordered:
        given = ctx["answers"][r["trip_id"]]
        mine = [
            counted[name][given[name].value]
            for name in fields.COUNTED
            if given.get(name) is not None and given[name].value in counted[name]
        ]
        timeline.append(
            {
                "trip_id": r["trip_id"],
                "t": r["trade"],
                "net": r["net"],
                "tags": tags.get(r["trip_id"], []),
                "mine": mine,
                "card": ctx["cards"][r["trip_id"]],
                "before": minute_before(ctx["cards"][r["trip_id"]].get("minute_before")),
            }
        )

    the_moment = ctx["moment"]
    split = None
    if the_moment is not None:
        after = [r for r in timeline if (r["t"].get("time_in") or "") > the_moment.closed]
        before = [r for r in timeline if r not in after]
        if after:
            after[0]["moment_before"] = True
        if after and before:
            split = {
                "before_n": len(before),
                "before_net": sum((r["net"] for r in before), Decimal(0)),
                "after_n": len(after),
                "after_net": sum((r["net"] for r in after), Decimal(0)),
            }
    cut = SHOWN if len(timeline) > SHOWN else len(timeline)
    folded = {r["trip_id"] for r in timeline[cut:]}

    # This day's answers: each tap on its trades and each answer to its own question.
    added = sum(
        1
        for r in rows
        for name in fields.CHOICES
        if ctx["answers"][r["trip_id"]].get(name) is not None
    ) + sum(1 for q in ctx["day_questions"] if q.key in ctx["day_latest"])
    day_net = sum((r["net"] for r in rows), Decimal(0))
    usual = ctx["usual"]
    if revealed and usual is None and record:
        # The usual counts same-day trades only, as the Journal page and Your process do.
        usual = mx.usual_losing_day(
            mx.daily_series(record), journal.period_start, mx.losing_days(record)
        )

    n_steps = len(the_steps)
    return {
        **ctx,
        "n_steps": n_steps,
        "step_at": current + 1 if current is not None else 0,
        "taps_left": n_steps - current if current is not None else 0,
        "n_all": len(timeline),
        "bars": bars(usual) if revealed else None,
        "body_class": "jx-body",
        # The day's own lines under its result: the count is said beside the net, so its line
        # goes unless it carries the dates a trade was held across; the gross and charges lines
        # stay (prose.day_lines, charges_words.basis_lines).
        "notes": ctx["paragraphs"] if ctx["held_said"] else ctx["paragraphs"][1:],
        "weekday": date.fromisoformat(journal.period_start).strftime("%A"),
        "steps": the_steps,
        "current": current,
        "revealed": revealed,
        "n_trades": len(rows),
        "won": sum(1 for r in rows if r["net"] > 0),
        "day_net": day_net,
        "usual": usual if revealed else None,
        "split": split if revealed else None,
        "counts": counts,
        "timeline_top": timeline[:cut],
        "timeline_more": timeline[cut:],
        "more_open": ctx["opened_trade"] in folded,
        "added": added,
        "tracker": tracker_line(record, fields.answers_by_trip(sess, trader)),
        "next_due": next_due(sess, trader, journal, record),
    }
