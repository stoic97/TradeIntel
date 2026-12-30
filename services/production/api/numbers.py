"""Your numbers (TICKET-988): his scoreboard, and his trades by the day he closed them, by days
left to expiry, and by book.

**Counted rows, never a verdict.** Each row is how many trades, how many of a hundred made
money, and what they came to. Nothing here says a day, a bucket or a book is good or bad, and
nothing is ranked or marked out. A sentence like that is a finding and has to pass the finding
bar on a ticket of its own.

**One formula each, all of them the report's.** Win rate is ``strike_rate`` (scratches in
neither), the averages are ``break_even``'s, the books are ``book_groups`` (the verdict's own
split), and the months are ``months_made_money``'s, on same-day trades. A row's "made money" needs
``BOOK_ROW_MINIMUM`` trades; below it the row says too few and still shows its count and result.

**Days are the day he closed**, in the instrument's zone, as the running result counts them.
Days left to expiry are calendar days from that day to the contract's expiry, read the way
the trade list reads it (``trade_list.left_bucket``), so a row and the list it opens agree.

**A figure that opens trades is their total, each as printed** (``SM.printed_sum``), so it and
the list it opens agree to the rupee. Which day is best or worst, and which days made money, are
still counted on the exact sums.

**Every row opens its trades.** Rows open the list of every trade with the matching filter
(``/mirror/fact/risk/trades``). A day opens the trades he closed that day (``closed_day``), the
ones its figure adds up: the day page lists the trades opened that day, which can be others.
"Other options" pools several books and has no single filter, so it is plain text.
"""

from __future__ import annotations

import calendar as _calendar
import math
import re
from collections import Counter
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, cast

from services.production.api import charts, formatting
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.api.figures import Figure
from services.production.ctr.adapters import units
from services.production.journal import constants as k
from services.production.mirror import metrics as mx
from services.production.rules import chips
from services.shared.market import closures

MINIMUM = mx.BOOK_ROW_MINIMUM
EVERY_TRADE = "risk"
"""The fact whose list is every trade on the record (scope_map.trades_behind)."""
TENTH = Decimal("0.1")


def _trades(**filters) -> str:
    return SM.see_all_href(EVERY_TRADE, **filters)


def same_day_or_every(trips: list[mx.Trip]) -> list[mx.Trip]:
    """The trades every figure on this page reads: the same-day trades when some trades were
    held past the day, otherwise every trade (nothing to set apart). Same order, same objects."""
    same = [t for t in trips if t.closed_same_day]
    return same if same and len(same) < len(trips) else trips


def closed_day_href(iso: str) -> str:
    """Every trade he closed on this date: the trades a day's figure on this page adds up."""
    return _trades(closed_day=iso)


def _side(net: Decimal) -> str:
    return "gain" if net > 0 else "loss" if net < 0 else "zero"


def _printed(trips: list[mx.Trip], nets: dict[str, Decimal] | None) -> dict[str, Decimal]:
    """Each trade's figure as every page prints it: the record's own when the caller has them
    (its context's ``printed``), else worked out over the same trades (``SM.trade_nets``)."""
    return nets if nets is not None else SM.trade_nets(trips)


def _rows(
    groups: Sequence[tuple[str, list[mx.Trip], str | None]],
    printed: dict[str, Decimal],
    nets: Sequence[Decimal] | None = None,
) -> list[dict]:
    """A row per group: its trades, its win rate from MINIMUM wins and losses, its result, and its
    bar,
    scaled to the largest result among the rows so each fills its half of the track. A row's
    result is the total of the trades it opens, each as printed (``SM.printed_sum``), unless the
    caller gives the rows' results as parts of a whole (``nets``)."""
    if nets is None:
        nets = [SM.printed_sum(trips, printed) for _, trips, _ in groups]
    scale = max((abs(n) for n in nets), default=Decimal(0))
    rows = []
    for (name, trips, href), net in zip(groups, nets, strict=True):
        rate = mx.strike_rate(trips).rate_percent if mx.rate_has_enough(trips) else None
        width = (abs(net) / scale * 50).quantize(TENTH, ROUND_HALF_UP) if scale else Decimal(0)
        rows.append(
            {
                "name": name,
                "href": href if trips else None,
                "trades": len(trips),
                "rate": rate,
                "net": net,
                "bar_side": _side(net),
                "bar_width": width,
            }
        )
    return rows


def has_expiry(trips: list[mx.Trip], expiries: dict) -> bool:
    """Whether any trade has a contract expiry to count: the expiry section and the grid's day
    chips are drawn only then. A record of shares alone would show four empty rows."""
    return any(TL.left_bucket(t, expiries) is not None for t in trips)


def build(
    trips: list[mx.Trip],
    expiries: dict,
    *,
    gross: bool,
    capital: Decimal | None = None,
    nets: dict[str, Decimal] | None = None,
) -> dict:
    """Everything the page draws; the template computes nothing. ``capital`` is the one he
    declared last on /budget, None if he has declared none (the deposit line is then hidden).
    ``nets`` is each trade's printed figure (``_printed``)."""
    printed = _printed(trips, nets)
    ordered = sorted(trips, key=lambda t: (t.exit_ts, t.trip_id))
    # The tiles are trading figures: same-day trades only. A position held past the day is said
    # on its own line (``held``) and mixed into none of them (the ruling of 23 Nov 2026).
    same = same_day_or_every(ordered)
    only = {"same_day": "yes"} if same is not ordered else {}

    def tile_href(iso: str) -> str:
        """The trades a tile counts: closed that day and, when the tiles read same-day trades,
        closed the day they opened too, so a tile opens exactly the trades it counts."""
        return _trades(closed_day=iso, **only)

    closed = _closed_days(same)  # in date order, so a tie goes to the earlier day
    by_day = {d: _exact_sum(ts) for d, ts in closed.items()}
    per_day = Counter({d: len(ts) for d, ts in closed.items()})
    best = max(by_day.items(), key=lambda kv: kv[1])
    worst = min(by_day.items(), key=lambda kv: kv[1])
    busiest = max(per_day.items(), key=lambda kv: kv[1])
    strike, even = mx.strike_rate(same), mx.break_even(same)
    months = mx.months_made_money(trips)
    held = mx.held_past_day(trips)

    tiles = {
        "winner": {
            "value": even.average_winner,
            "count": strike.wins,
            "href": _trades(result="winners", **only),
        },
        "loser": {
            "value": None if even.average_loser is None else -even.average_loser,
            "count": strike.losses,
            "href": _trades(result="losers", **only),
        },
        "best_day": {
            "value": SM.printed_sum(closed[best[0]], printed),
            "day": best[0],
            "href": tile_href(best[0]),
        },
        "worst_day": {
            "value": SM.printed_sum(closed[worst[0]], printed),
            "day": worst[0],
            "href": tile_href(worst[0]),
        },
        "months": {
            "made": months.made,
            "of": months.of,
            # No month made money: no link, as a list with no trade in it shows every trade.
            "href": _trades(line="months") if months.made else None,
        },
        "per_day": {
            "value": (Decimal(len(same)) / len(by_day)).quantize(TENTH, ROUND_HALF_UP),
            "most": busiest[1],
            "day": busiest[0],
            "href": tile_href(busiest[0]),
        },
    }

    left: dict[str, list[mx.Trip]] = {value: [] for value, _, _, _ in TL.LEFT_BUCKETS}
    no_expiry = 0
    for t in ordered:
        bucket = TL.left_bucket(t, expiries)
        if bucket is None:
            no_expiry += 1
        else:
            left[bucket[1]].append(t)
    expiry_rows = [
        (label, left[value], _trades(left=value)) for value, label, _, _ in TL.LEFT_BUCKETS
    ]

    book_rows = [
        (name, ts, None if name == mx.OTHER_OPTIONS else _trades(book=name))
        for name, ts in mx.book_groups(trips)
    ]

    deposit = mx.fixed_deposit(trips, capital, k.FIXED_DEPOSIT_RATE_PERCENT)

    return {
        "trades": len(trips),
        "first": ordered[0].exit_ts.date().isoformat(),
        "last": ordered[-1].exit_ts.date().isoformat(),
        "gross": gross,
        "minimum": MINIMUM,
        "tiles": tiles,
        "expiry": _rows(expiry_rows, printed),
        "held": {"count": held.count, "net": held.net},
        # The sentence above the figures names same-day trades only when that is what sets them
        # apart: some trades were held past the day and some closed the day they opened.
        "same_day_basis": same is not ordered,
        "no_expiry": no_expiry,
        "books": _rows(book_rows, printed),
        # The expiry section is drawn only when a trade has an expiry to count: a record of
        # shares alone would show four empty rows (TICKET-1176).
        "has_expiry": has_expiry(ordered, expiries),
        # The record beside a fixed deposit on his capital, over the same dates (TICKET-1159),
        # and the net as an amount, for the sentence that says made or lost.
        "deposit": deposit,
        "deposit_amount": abs(deposit.net) if deposit else None,
        "deposit_read_on": k.FIXED_DEPOSIT_RATE_READ_ON,
        # The interest is said as about a figure, so it is the nearest rupee, not the cut.
        "deposit_about": formatting.nearest_rupee(deposit.interest) if deposit else None,
    }


# ---------- Your calendar (TICKET-993) ----------

MONTHS_SHOWN = 12
"""On All, the latest this many months; "Show all N months" asks for the rest."""
SCALE_AT = Decimal("0.9")
"""A cell's colour is measured against this percentile of the day results in view, so one huge
day doesn't wash every other cell out. Beyond it, a cell takes the strongest step."""
WEEKDAY_LETTERS = ("M", "T", "W", "T", "F", "S", "S")


def _percentile(values: list[Decimal], at: Decimal) -> Decimal:
    """Linear between ranks (numpy's default): with few days, the nearest rank would be the
    largest day, and the scale would be the outlier it exists to set aside."""
    if not values:
        return Decimal(0)
    ordered = sorted(values)
    pos = at * (len(ordered) - 1)
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (pos - low) * (ordered[high] - ordered[low])


def _shut() -> frozenset[date]:
    """NSE's closed weekdays: only to grey a day with no trades, never to move one."""
    known = closures.load().get("NSE")
    return known.closed if known else frozenset()


def _cell_short(net: Decimal) -> Figure:
    """A day's result short enough for a calendar cell on desktop: +1.8k, −620, 0. The chart
    toolkit's short form without the rupee sign (the cell is small; the table says rupees)."""
    text = charts.short(net).replace("₹", "")
    if text.lstrip("−-") == "0":  # paise either side of nothing read as the title's ₹0
        return Figure("0", "rupees", of="that day's result")
    if net > 0:
        text = "+" + text
    return Figure(text, "rupees", of="that day's result")


def underlying_name(symbol: str) -> str:
    """The word a calendar cell carries for a contract: its underlying's name, the letters the
    broker's symbol starts with (NIFTY, SENSEX, CRUDEOIL), never a price or a date."""
    match = re.match(r"[A-Za-z&]+", symbol.strip())
    return (match.group(0) if match else symbol.strip()).upper()


def expiry_days(trips: list[mx.Trip], expiries: dict) -> dict[str, dict]:
    """The days his own contracts expired, from the record's expiry lookup only:
    each date with the underlyings' names and the contracts of his that expired on it."""
    days: dict[str, dict] = {}
    for t in trips:
        expiry = TL.expiry_of(t, expiries)
        if expiry is None:
            continue
        iso = expiry.isoformat()
        day = days.setdefault(iso, {"names": set(), "contracts": set()})
        day["names"].add(underlying_name(t.lines[0].symbol))
        day["contracts"].add(t.lines[0].instrument)
    return days


def calendar(
    trips: list[mx.Trip],
    *,
    show_all: bool = False,
    year_chosen: bool = False,
    expiries: dict | None = None,
    nets: dict[str, Decimal] | None = None,
) -> dict:
    """His calendar: a block a month, newest first, a cell a day he closed trades on.

    A day's result is the total of the trades its cell opens, each as printed (``nets``, as
    ``_printed`` reads it); the days traded, their counts and each month's result are the running
    result's own candles (986). A day is the day he closed.
    A day one of his contracts expired carries its underlying's name as a word,
    read from every trade he holds, not only the cells' same-day trades.
    """
    expired = expiry_days(trips, expiries or {})
    same = same_day_or_every(sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)))
    only = {"same_day": "yes"} if len(same) < len(trips) else {}
    run = mx.running_result(same)  # the same trades as the tiles, so a cell and its tile agree
    days = {c.period: c for c in run.candles["day"]}
    printed = _printed(trips, nets)
    results = {d: SM.printed_sum(ts, printed) for d, ts in _closed_days(same).items()}
    months = list(reversed(run.candles["month"]))
    cut = None
    if not show_all and not year_chosen and len(months) > MONTHS_SHOWN:
        cut = (MONTHS_SHOWN, len(months))
        months = months[:MONTHS_SHOWN]
    shown = {m.period for m in months}
    in_view = [c for p, c in days.items() if p[:7] in shown]
    scale = _percentile([abs(results[c.period]) for c in in_view], SCALE_AT)
    shut = _shut()

    blocks = []
    for m in months:
        year, month = (int(x) for x in m.period.split("-"))
        weeks = []
        for week in _calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
            row: list[dict[str, Any] | None] = []
            for d in week:
                if d.month != month:
                    row.append(None)
                    continue
                iso = d.isoformat()
                c = days.get(iso)
                traded = c is not None and c.trades > 0
                day_c = cast(mx.Candle, c)  # read only when traded, and traded means c is there
                href = None
                if traded:
                    href = _trades(closed_day=iso, **only)
                row.append(
                    {
                        "day": d.day,
                        "iso": iso,
                        "net": results[iso] if traded else None,
                        "trades": day_c.trades if traded else 0,
                        "tone": charts.cell_tone(results[iso] if traded else None, scale),
                        "href": href,
                        "closed": not traded and d.weekday() < 5 and d in shut,
                        "short": _cell_short(results[iso]) if traded else None,
                        "expiry": tuple(sorted(expired[iso]["names"])) if iso in expired else (),
                    }
                )
            weeks.append(row)
        blocks.append(
            {
                "period": m.period,
                "label": date(year, month, 1).strftime("%b %Y"),
                "net": m.net,
                "trades": m.trades,
                "weeks": weeks,
            }
        )

    rows = [
        [
            formatting.day(c.period),
            Figure(c.trades, units.noun()),
            Figure(results[c.period], "rupees"),
        ]
        for c in sorted(in_view, key=lambda c: c.period, reverse=True)
        if c.trades
    ]
    listed = [
        {
            "iso": iso,
            "names": sorted(expired[iso]["names"]),
            "contracts": sorted(expired[iso]["contracts"]),
            "href": _trades(expired_on=iso),
        }
        for iso in sorted(expired, reverse=True)
        if iso[:7] in shown
    ]
    return {
        "months": blocks,
        "expiry_days": listed,
        "cut": cut,
        "all_href": "?months=all#calendar",
        "scale": scale,
        "letters": WEEKDAY_LETTERS,
        "table": charts.text_table(
            rows,
            ["Day", units.noun().capitalize(), "Result"],
            caption=(
                "Every day you closed a trade in the months shown, as numbers"
                if cut
                else "Every day you closed a trade, as numbers"
            ),
        ),
    }


# ---------- When you trade (TICKET-994) ----------

DAYS = (("all", "All days"), ("expiry", "Expiry day"), ("other", "Other days"))
SPLIT_AT = 15
"""Past MAX_COLUMNS hours, the grid splits into the hours before this and from it."""
MAX_COLUMNS = 13
"""The hour columns a phone fits at 24 px each beside the weekday labels, without scrolling."""
CELL_W, CELL_H, LABEL_W, HEAD_H = 24, 22, 34, 14


def when(
    trips: list[mx.Trip],
    expiries: dict,
    *,
    days: str = "all",
    has_expiry: bool = True,
    nets: dict[str, Decimal] | None = None,
) -> dict:
    """Weekday x hour, by when he opened the trade, as the trade list's hour filter reads it.

    Each cell is its trades' result, toned against the 90th percentile of the cells in view and
    hatched under the clock's own minimum. No cell is called best or worst; the figures are in
    each cell's tap target and in the text table.

    ``has_expiry`` is build's own rule for the expiry section. A record with no contract expiry
    has no day to split by, so it is offered no day chips and no line about the trades left out
    of them; every trade is in the grid. A cell's result is the total of the trades it opens,
    each as printed (``nets``, as ``_printed`` reads it).
    """
    printed = _printed(trips, nets)
    days = days if days in dict(DAYS) and has_expiry else "all"
    side = {t.trip_id: TL.expiry_day_or_not(t, expiries) for t in trips}
    left_out = sum(1 for choice in side.values() if choice is None) if has_expiry else 0
    shown = (
        trips
        if days == "all"
        # side[...] is not None is checked first, so the cast holds where it is read
        else [
            t
            for t in trips
            if side[t.trip_id] is not None and cast(TL.Choice, side[t.trip_id])[1] == days
        ]
    )

    cells: dict[tuple[int, int], list[mx.Trip]] = {}
    for t in shown:
        cells.setdefault((t.entry_ts.weekday(), t.entry_ts.hour), []).append(t)
    results = {k: SM.printed_sum(ts, printed) for k, ts in cells.items()}
    scale = _percentile([abs(n) for n in results.values()], SCALE_AT)
    weekdays = [*range(5), *sorted({d for d, _ in cells if d >= 5})]
    hours = sorted({h for _, h in cells})
    if len(hours) > MAX_COLUMNS:
        splits = [[h for h in hours if h < SPLIT_AT], [h for h in hours if h >= SPLIT_AT]]
    else:
        splits = [hours]

    def cell(day: int, hour: int, column: int, row: int) -> dict:
        ts = cells.get((day, hour), [])
        net = results.get((day, hour))
        x, y = LABEL_W + CELL_W * column + 1, HEAD_H + CELL_H * row + 1
        hatched = 0 < len(ts) < mx.SMALL_SAMPLE_TRIPS
        chip = {"days": days} if days != "all" else {}
        return {
            "hour": hour,
            "trades": len(ts),
            "net": net if ts else None,
            "x": x,
            "y": y,
            "tone": charts.cell_tone(net if ts else None, scale),
            "hatched": hatched,
            "hatch": charts.hatch(x, y, CELL_W - 2, CELL_H - 2) if hatched else None,
            "href": _trades(opened=TL.WEEKDAYS[day].lower(), hour=str(hour), **chip)
            if ts
            else None,
        }

    blocks = []
    # A choice with no trade in it draws no grid: the weekday labels alone are not one.
    for part in splits if hours else []:
        rows = [
            {
                "weekday": TL.WEEKDAYS[d],
                "short": TL.WEEKDAYS[d][:3],
                "y": HEAD_H + CELL_H * r,
                "cells": [cell(d, h, c, r) for c, h in enumerate(part)],
            }
            for r, d in enumerate(weekdays)
        ]
        blocks.append(
            {
                "hours": list(part),
                "rows": rows,
                "columns": [
                    {"hour": h, "x": LABEL_W + CELL_W * c + CELL_W // 2} for c, h in enumerate(part)
                ],
                "width": LABEL_W + CELL_W * len(part),
                "height": HEAD_H + CELL_H * len(weekdays),
            }
        )

    table = []
    for d in weekdays:
        for h in hours:
            ts = cells.get((d, h))
            if not ts:
                continue
            rate = mx.strike_rate(ts).rate_percent if mx.rate_has_enough(ts) else None
            table.append(
                [
                    TL.WEEKDAYS[d],
                    f"{h:02d}:00",
                    Figure(len(ts), units.noun()),
                    Figure(results[(d, h)], "rupees"),
                    Figure(rate, "percent") if rate is not None else "too few",
                ]
            )
    return {
        "days": days,
        "left_out": left_out,
        "scale": scale,
        "blocks": blocks,
        "chips": [
            {"label": label, "href": f"?days={value}#when", "on": value == days}
            for value, label in DAYS
        ]
        if has_expiry
        else [],
        "cell_w": CELL_W - 2,
        "cell_h": CELL_H - 2,
        "table": charts.text_table(
            table,
            ["Day", "Hour", units.noun().capitalize(), "Result", "Made money"],
            caption="Every hour you opened trades in, as numbers",
        ),
    }


# ---------- The shape of your days: four sections, each its own function and include ----------

WORST_SHARE = Decimal("0.1")
WORST_AT_LEAST = 5
"""His worst tenth of traded days, and never fewer than five (or all he has, if fewer)."""


def _closed_days(trips: list[mx.Trip]) -> dict[str, list[mx.Trip]]:
    """His trades by the day he closed them, as the calendar counts a day."""
    days: dict[str, list[mx.Trip]] = {}
    for t in sorted(trips, key=lambda t: (t.exit_ts, t.trip_id)):
        days.setdefault(t.exit_ts.date().isoformat(), []).append(t)
    return days


def _exact_sum(trips: list[mx.Trip]) -> Decimal:
    """What these trades came to before any rounding: ranks days, never printed."""
    return sum((t.net for t in trips), Decimal(0))


def _state(net: Decimal) -> str:
    return "made" if net > 0 else "lost" if net < 0 else "level"


def worst_books(trips: list[mx.Trip], nets: dict[str, Decimal] | None = None) -> dict:
    """Your books on your worst days: each worst day, which of his books lost, made money or
    didn't trade. The books are the verdict's split (``book_groups``); shown from two books. A
    day's result, and a book's on it, is the total of the trades it opens, each as printed
    (``nets``, as ``_printed`` reads it)."""
    books = mx.book_groups(trips)
    if len(books) < 2:
        return {"shown": False}
    book_of = {t.trip_id: name for name, ts in books for t in ts}
    # The days this page counts everywhere else: the same-day trades when some were held past
    # the day, so a date's row here equals its tile and its calendar cell.
    same = same_day_or_every(trips)
    only = {"same_day": "yes"} if len(same) < len(trips) else {}
    printed = _printed(trips, nets)
    days = _closed_days(same)
    exact = {d: _exact_sum(ts) for d, ts in days.items()}
    # a day he made money or finished level is never worst
    losing = [d for d in days if exact[d] < 0]
    n = min(len(losing), max(WORST_AT_LEAST, math.ceil(len(days) * WORST_SHARE)))
    if not n:
        return {"shown": False}
    worst = sorted(losing, key=lambda d: (exact[d], d))[:n]
    rows, all_lost = [], 0
    for d in worst:
        cells: list[dict[str, Any]] = []
        for name, _ in books:
            ts = [t for t in days[d] if book_of[t.trip_id] == name]
            if not ts:
                cells.append(
                    {
                        "book": name,
                        "state": "none",
                        "net": None,
                        "trades": 0,
                        "tone": charts.cell_tone(None, Decimal(1)),
                        "href": None,
                    }
                )
                continue
            net = SM.printed_sum(ts, printed)
            cells.append(
                {
                    "book": name,
                    "state": _state(net),
                    "net": net,
                    "trades": len(ts),
                    "tone": charts.cell_tone(net, abs(net) or Decimal(1)),
                    "href": _trades(closed_day=d, book_group=name, **only),
                }
            )
        traded = [c for c in cells if c["state"] != "none"]
        all_lost += all(c["state"] == "lost" for c in traded)
        rows.append(
            {
                "day": d,
                "net": SM.printed_sum(days[d], printed),
                "href": _trades(closed_day=d, **only),
                "cells": cells,
            }
        )
    return {
        "shown": True,
        "books": [name for name, _ in books],
        "days": rows,
        "count": n,
        "all_lost": all_lost,
    }


def day_trades_title() -> str:
    """The groups of days' heading, in what the record counts: "Your days by how many trades
    you took", or, where each line is one contract's whole day, how many contracts he traded
    (a day's count of contract-days is its count of contracts)."""
    if units.current() == units.CONTRACT_DAY:
        return "Your days by how many contracts you traded"
    return "Your days by how many trades you took"


def day_trades(trips: list[mx.Trip], nets: dict[str, Decimal] | None = None) -> dict:
    """Your days by how many trades you took: his days in thirds at his own cut points, and for
    each third its days, trades, result and how many of a hundred days made money. A result is
    the total of the trades the row opens, each as printed (``nets``, as ``_printed`` reads it).
    Same-day trades only, as every figure on this page (``same_day_or_every``)."""
    printed = _printed(trips, nets)
    same = same_day_or_every(trips)
    thirds, choice = TL.day_thirds(same)
    days = _closed_days(same)
    out = []
    for place, (value, label, _lo, _hi) in enumerate(thirds):
        mine = {d: ts for d, ts in days.items() if choice[ts[0].trip_id][0] == place}
        made = sum(1 for ts in mine.values() if _exact_sum(ts) > 0)
        out.append(
            {
                "label": label,
                "value": value,
                "days": len(mine),
                "trades": sum(len(ts) for ts in mine.values()),
                "net": SM.printed_sum([t for ts in mine.values() for t in ts], printed),
                "rate": (Decimal(made * 100) / len(mine)).quantize(TENTH, ROUND_HALF_UP)
                if len(mine) >= MINIMUM
                else None,
                "href": _trades(day_trades=value),
            }
        )
    return {"thirds": out, "minimum": MINIMUM, "title": day_trades_title()}


def _split(
    trips: list[mx.Trip], read, choices
) -> tuple[list[tuple[str, list[mx.Trip], str | None]], int]:
    groups: dict[str, list[mx.Trip]] = {value: [] for _, value, _ in choices}
    left_out = 0
    for t in sorted(trips, key=lambda t: (t.entry_ts, t.trip_id)):
        chosen = read(t, {})
        if chosen is None:
            left_out += 1
        else:
            groups[chosen[1]].append(t)
    return [(label, groups[value], None) for _, value, label in choices], left_out


def first_half_hour(trips: list[mx.Trip], nets: dict[str, Decimal] | None = None) -> dict:
    """Your first 30 minutes: trades opened within 30 minutes of their own session's open
    (NSE 09:15, MCX 09:00), against the rest. A trade no profile gives an open for is apart."""
    groups, left_out = _split(trips, TL.opening, TL.OPENINGS)
    groups = [
        (n, ts, _trades(opening=v))
        for (n, ts, _), (_, v, _) in zip(groups, TL.OPENINGS, strict=True)
    ]
    return {
        "rows": _rows(groups, _printed(trips, nets)),
        "left_out": left_out,
        "opens": TL.session_opens(trips),
    }


def first_minutes_offer(
    trips: list[mx.Trip], nets: dict[str, Decimal] | None = None
) -> tuple[str, int] | None:
    """The rule Your focus may offer from his first 30 minutes: "No trades in the first N
    minutes" at the clock's own 30, when those trades made less a trade than the rest. Read off
    ``first_half_hour``'s two rows, so the offer and the figure it came from are one count. None
    when either side has no trades, or the first 30 minutes is not worse a trade."""
    first, rest = first_half_hour(trips, nets)["rows"]
    if not first["trades"] or not rest["trades"]:
        return None
    # Cross-multiplied, so no division rounds: first / n_first < rest / n_rest.
    if first["net"] * rest["trades"] >= rest["net"] * first["trades"]:
        return None
    return "first_minutes", chips.FIRST_MINUTES_DEFAULT


def overnight(
    trips: list[mx.Trip], nets: dict[str, Decimal] | None = None, whole: int | None = None
) -> dict:
    """Held past the day against closed the same day: the one held set (``mx.held_past_day``)
    and ``mx.same_day_trips``, every book, shares included. The longest hold in calendar days.

    ``whole`` is how many positions his whole record held past the day, when these trades are a
    part of it (a report filter): the held line then says how many of his whole it shows."""
    held = mx.held_past_day(trips).trips
    longest = max(
        held, key=lambda t: ((t.exit_ts.date() - t.entry_ts.date()).days, t.trip_id), default=None
    )
    groups = [
        (label, ts, _trades(overnight=v))
        for (_, v, label), ts in zip(TL.OVERNIGHTS, (held, mx.same_day_trips(trips)), strict=True)
    ]
    # The two parts of the result, as Scope home's Where the money went prints them and as their
    # lists total (trade_list.held_parts): they add up to the result to the rupee.
    parts = TL.held_parts(trips)
    return {
        "rows": _rows(groups, _printed(trips, nets), [parts[v] for _, v, _ in TL.OVERNIGHTS]),
        "held": len(held),
        "whole": whole if whole is not None and whole > len(held) else None,
        "longest": (longest.exit_ts.date() - longest.entry_ts.date()).days if longest else None,
        "longest_href": _trades(held_days=(longest.exit_ts.date() - longest.entry_ts.date()).days)
        if longest
        else None,
    }
