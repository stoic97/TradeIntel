"""Home's middle: Your process, What's working, Net P&L by day of week and Your focus.

Ported from the local prototype ``proto/home-story`` (round 13). Every figure is read from a
function another page already prints it from (the hero screens' own sides, ``process``'s lines,
``rules/``' cards) or is that page's list summed with ``scope_map.printed_sum``, so a figure is the
total of the trades its link opens.

**Like for like.** Where the two sides of a habit hold different numbers of trades (after a win
against after a loss, the first 30 minutes against the rest of the day), each side is said per
trade (its total over its trades, to the nearest rupee) and ordered by that, never by totals: a
side of 40 trades and a side of 4 are never set against each other in rupees. Size is compared as
made money x of 100 on each side, which is per trade already. Risk is the one pair said in
totals: its two sides are matched in rupees by construction (the fewest best wins that made as
much as the worst trades lost), so its comparison is the two counts its labels carry.

**Colour.** The better side is never green when it lost: its bar is a faded red.

Nothing here says "would have", grades a habit or gives advice.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from services.production.api import charts, formatting
from services.production.api import how_you_got_here as how
from services.production.api import process as P
from services.production.api import scope_map as SM
from services.production.api import trade_list as TL
from services.production.ctr.adapters import units
from services.production.mirror import metrics as mx
from services.production.rules import chips
from services.production.rules import your_rules as YR

TENTH = Decimal("0.1")
WORKING_ROWS = 4
"""What's working shows at most this many rows, money rows first."""
FOCUS_WEEKS = 4
"""Your focus's strip: the last four weeks of his file, Monday to Friday."""
LAST_DAYS = 30
"""What's working's observations read his last 30 trading days."""


def trades_href(**filters) -> str:
    return SM.see_all_href("risk", **filters)


def _lots(n) -> str:
    return "lot" if n == 1 else "lots"


def _rate(group) -> Decimal:
    """Made money x of 100, to the whole number, as the Size row's bars write it."""
    return (Decimal(sum(t.is_win for t in group)) * 100 / len(group)).quantize(
        Decimal(1), ROUND_HALF_UP
    )


def per_trade(net: Decimal, trades: int) -> Decimal:
    """A side's total over its trades, to the nearest rupee (half up): the like-for-like figure."""
    return formatting.nearest_rupee(net / trades)


@dataclass(frozen=True)
class PerTrade:
    """One side as Home prints it: per trade, its trades, its total. The same shape as the
    hero screens' own helper the per-trade heroes work adds (``heroes.per_trade_sides``), so
    Home moves to that one by changing one import."""

    label: str
    per_trade: Decimal | None
    trades: int
    total: Decimal
    href: str | None
    enough: bool


def per_trade_sides(sides) -> tuple[PerTrade, PerTrade]:
    """Each side's per trade, trade count and total, the worse per trade first (exact, before
    rounding; a tie keeps their order); by total when a side has no trades."""
    a, b = sides
    if a.trades and b.trades:
        flip = b.net / b.trades < a.net / a.trades
    else:
        flip = b.net < a.net
    low, high = (b, a) if flip else (a, b)
    first, second = (
        PerTrade(
            s.label,
            per_trade(s.net, s.trades) if s.trades else None,
            s.trades,
            s.net,
            s.href,
            s.enough,
        )
        for s in (low, high)
    )
    return first, second


def _split(better, worse) -> Decimal:
    a, b = abs(Decimal(better)), abs(Decimal(worse))
    return (a / (a + b or Decimal(1)) * 100).quantize(TENTH)


# ---------- Your process ----------


@dataclass(frozen=True)
class Sizes:
    """The Size row's two groups, as Your process's sizing line splits them."""

    usual_lots: int
    usual: list
    biggest: list

    @property
    def top(self) -> int:
        return min(t.lots for t in self.biggest)


def process_rows(trips) -> dict:
    """Your process's risk and sizing rows over his whole record, built once: the same builders
    the Your process page and its old Home card read (``process.risk``, ``process.sizing``)."""
    reading = P.Reading(list(trips))
    return {"risk": P.risk(reading), "sizing": P.sizing(reading)}


def sizes(trips, rows: dict | None = None) -> Sizes | None:
    """Usual size against the biggest sizes, from Your process's own sizing line, when each side
    has enough trades for a rate (``process.RATE_AT``)."""
    rows = rows if rows is not None else process_rows(trips)
    sz = rows.get("sizing")
    if not (sz and sz.lines and "biggest" in sz.lines[0].sets):
        return None
    by_id = {t.trip_id: t for t in trips}
    sets = sz.lines[0].sets
    big = [by_id[i] for i in sets["biggest"]]
    usual = [by_id[i] for i in sets.get("usual", ())]
    u = mx.usual_lots([t for t in trips if mx.in_lots(t)])
    if u is None or len(big) < P.RATE_AT or len(usual) < P.RATE_AT:
        return None
    return Sizes(u, usual, big)


def pairs(record, facts: dict) -> list[tuple[str, tuple, str]]:
    """The two habits read off the hero screens' own blocks, on his whole record
    (``routes_mirror.whole_record``): after a loss against after a win (the after-a-loss screen's
    "Same way again" sides, each the next trades as their list adds up), and the first 30 minutes
    against the rest (the clock screen's two rows). Each with the page its "Why? ›" opens."""
    from services.production.api import heroes as H
    from services.production.api import numbers as N

    if record is None:
        return []
    rtrips, _imp, ctx = record
    out: list[tuple[str, tuple, str]] = []
    if not (facts.get("same-way") or {"state": "none"})["state"]:
        sides = (
            H._list_side("same-way", ctx, "loss", "After a loss", True),
            H._list_side("same-way", ctx, "win", "After a win", True),
        )
        out.append(("After a win or loss", sides, SM.fact_href("same-way", lens=False)))
    rows = N.first_half_hour(rtrips, SM.printed(ctx))["rows"]
    out.append(
        (
            "First 30 minutes",
            tuple(H._row_side(r) for r in rows),
            SM.hero_href("clock") + "#hero-first-30",
        )
    )
    return out


def habits(
    pairs_: list[tuple[str, tuple, str]], trips, nets, rows: dict | None = None
) -> list[dict]:
    """Your process: five habits, each split two ways, the better side first. After a win or loss
    and the first 30 minutes are ``pairs`` (the hero screens' own sides), said a trade; size, risk
    and months read Your process's lines."""
    out = []
    for name, two, href in pairs_:
        if len(two) != 2 or not all(x.trades for x in two):
            continue
        worse, better = (
            {"label": x.label, "value": x.per_trade, "trades": x.trades, "href": x.href}
            for x in per_trade_sides(two)
        )
        out.append(_row(name, "per_trade", better, worse, href))
    rows = rows if rows is not None else process_rows(trips)
    s = sizes(trips, rows)
    if s is not None:
        usual: dict[str, Any] = {
            "label": f"Usual {formatting.usual_size(s.usual_lots)} {_lots(s.usual_lots)}",
            "value": _rate(s.usual),
            "href": P.href("usual"),
        }
        big: dict[str, Any] = {
            "label": f"{formatting.count(s.top)} lots or more",
            "value": _rate(s.biggest),
            "href": P.href("biggest"),
        }
        better, worse = (big, usual) if big["value"] > usual["value"] else (usual, big)
        out.append(_row("Size", "rate", better, worse, SM.fact_href("size", lens=False)))
    by_id = {t.trip_id: t for t in trips}
    risk = rows.get("risk")
    if risk and risk.lines and risk.lines[0].meets and risk.lines[0].sets.get("best-wins"):
        sets = risk.lines[0].sets
        worst = [by_id[i] for i in sets["worst"]]
        best = [by_id[i] for i in sets["best-wins"]]
        out.append(
            _row(
                "Risk",
                "rupees",
                {
                    "label": f"Best {formatting.count(len(best))} wins",
                    "value": SM.printed_sum(best, nets),
                    "href": P.href("best-wins"),
                },
                {
                    "label": f"Worst {formatting.count(len(worst))} trades",
                    "value": SM.printed_sum(worst, nets),
                    "href": P.href("worst"),
                },
                SM.hero_href("money"),
            )
        )
    # The one place the months figure is decided, so Home, /process and Your numbers agree.
    months = mx.months_made_money(trips)
    if months.of:
        row = _row(
            "Consistency",
            "months",
            {"label": "Months that made money", "value": months.made, "href": P.href("months")},
            {"label": "Months that lost", "value": months.of - months.made, "href": None},
            "/process",
        )
        row["dots"] = [
            {"tone": "gain" if made else "loss", "label": how.label(period, "month")}
            for period, made in months.months
        ]
        out.append(row)
    return out


def _row(name: str, kind: str, better: dict, worse: dict, href: str) -> dict:
    """One habit: its better side first. A money side's tone is its own sign, so a better side
    that lost is red (faded on the bar), never green."""
    money = kind in ("rupees", "per_trade")
    for side in (better, worse):
        side["tone"] = formatting.tone(side["value"]) if money else "plain"
    return {
        "name": name,
        "kind": kind,
        "better": better,
        "worse": worse,
        "bw": _split(better["value"], worse["value"]),
        # the better side's bar: green only when it made money
        "bar_a": ("gain" if better["value"] > 0 else "lost") if money else "plain",
        "bar_b": ("loss" if worse["value"] < 0 else "kept") if money else "plain",
        "href": href,
    }


# ---------- What's working ----------


def working(groups: list[dict], chip: dict | None, trips, nets) -> list[dict]:
    """What's working's money rows: each hero finding's winning side and each book, when it made
    money, largest first; never the Your edge finding (``chip``, the Start here group)."""
    out = []
    for g in groups:
        if not g.get("sides") or (chip and g.get("key") == chip.get("key")):
            continue
        hi = max(g["sides"], key=lambda s: s.net)
        if hi.net > 0:
            out.append(
                {"group": g["name"], "label": hi.label, "net": hi.net, "href": hi.href or g["href"]}
            )
    for name, ts in mx.book_groups(trips):
        net = SM.printed_sum(ts, nets)
        if net > 0:
            out.append(
                {
                    "group": "Book",
                    "label": name,
                    "net": net,
                    "href": None if name == mx.OTHER_OPTIONS else trades_href(book=name),
                }
            )
    out.sort(key=lambda c: -c["net"])
    out = out[:WORKING_ROWS]
    top = max((c["net"] for c in out), default=Decimal(1)) or Decimal(1)
    for c in out:
        c["w"] = (c["net"] / top * 100).quantize(TENTH)
    return out


def noticed(trips, nets, worst: str | None = None) -> list[dict]:
    """What's working's observations: short facts that hold for him in this file, each only when
    it is true, none of them a loss. Each opens what it counts. ``worst`` is the day-of-week
    chart's outlined day, so the two never name different days."""
    days = sorted({t.trading_day for t in trips})
    if not days:
        return []
    recent_days = set(days[-LAST_DAYS:])
    recent = [t for t in trips if t.trading_day in recent_days]
    by_day: dict[str, list] = defaultdict(list)
    for t in recent:
        by_day[t.trading_day].append(t)
    out: list[dict[str, Any]] = []
    best = sorted(((SM.printed_sum(v, nets), d) for d, v in by_day.items()), reverse=True)[:3]
    if len(best) == 3 and all(n > 0 for n, _ in best):
        counts = sorted(len(by_day[d]) for _, d in best)
        rng = f"{counts[0]}" if counts[0] == counts[-1] else f"{counts[0]}–{counts[-1]}"
        out.append(
            {
                "key": "best-days",
                "text": f"Your 3 best days in the last 30 had {rng} {units.noun(counts[-1])} each.",
                "href": f"/mirror/day/{best[0][1]}",
                "icon": "calendar",
            }
        )
    opts = [t for t in trips if mx.in_lots(t)]
    u = mx.usual_lots(opts) if opts else None
    if u is not None:
        last5 = [d for d in days[-5:] if any(mx.in_lots(t) for t in trips if t.trading_day == d)]
        if len(last5) == 5:
            kept = sum(
                1
                for d in last5
                if all(t.lots == u for t in trips if t.trading_day == d and mx.in_lots(t))
            )
            out.append(
                {
                    "key": "usual-size",
                    "text": f"Your last 5 sessions: {kept} stayed at your usual "
                    f"{formatting.usual_size(u)} {_lots(u)}.",
                    "href": "/process",
                    "icon": "stack",
                }
            )
    if recent:
        bt = max(recent, key=lambda t: (nets[t.trip_id], t.trip_id))
        if nets[bt.trip_id] > 0:
            out.append(
                {
                    "key": "best-trade",
                    "text": f"Your best trade in the last 30: {bt.symbol}, held "
                    f"{formatting.hold(bt.holding_seconds)}",
                    "figure": nets[bt.trip_id],
                    "href": f"/mirror/day/{bt.trading_day}",
                    "icon": "star",
                }
            )
    weeks: dict[str, list] = defaultdict(list)
    for t in trips:
        closed = t.exit_ts.date()
        weeks[(closed - timedelta(days=closed.weekday())).isoformat()].append(t)
    order = sorted(weeks)
    week_net = {w: SM.printed_sum(weeks[w], nets) for w in order}
    if len(order) >= 2 and week_net[order[-1]] > 0 and week_net[order[-2]] <= 0:
        prior = next((w for w in reversed(order[:-1]) if week_net[w] > 0), None)
        if prior:
            out.append(
                {
                    "key": "first-week",
                    "text": "First week that made money since the week of "
                    f"{formatting.day(prior)}.",
                    "figure": week_net[order[-1]],
                    "icon": "calendar",
                    "href": trades_href(week=order[-1]),
                }
            )
    last_day = date.fromisoformat(days[-1])
    wd_last: dict[int, str] = {}
    for d in days:
        wd_last[date.fromisoformat(d).weekday()] = d
    wd = TL.WEEKDAYS.index(worst) if worst in TL.WEEKDAYS else None
    if (
        worst is not None
        and wd is not None
        and wd in wd_last
        and (last_day - date.fromisoformat(wd_last[wd])).days > 7
    ):
        out.append(
            {
                "key": "weekday",
                "text": f"You haven't traded on a {worst} since {formatting.day(wd_last[wd])}.",
                "href": trades_href(opened=worst.lower()),
                "icon": "calendar",
            }
        )
    return out


# ---------- Net P&L by day of week ----------


def weekdays(same, nets, only: dict) -> dict | None:
    """Same-day trades by the weekday he opened them, each bar the total of the trades it opens.
    Hatched under the clock's own minimum (``mx.SMALL_SAMPLE_TRIPS``) or on a weekend special
    session; the worst counted day is outlined."""
    groups: dict[int, list] = defaultdict(list)
    for t in same:
        groups[t.entry_ts.weekday()].append(t)
    if not groups:
        return None
    days = [*range(5), *sorted(d for d in groups if d >= 5)]
    rows: list[dict[str, Any]] = []
    for d in days:
        ts = groups.get(d, [])
        rows.append(
            {
                "short": TL.WEEKDAYS[d][:3],
                "name": TL.WEEKDAYS[d],
                "trades": len(ts),
                "net": SM.printed_sum(ts, nets) if ts else None,
                "few": 0 < len(ts) < mx.SMALL_SAMPLE_TRIPS,
                "special": d >= 5 and bool(ts),
                "href": trades_href(opened=TL.WEEKDAYS[d].lower(), **only) if ts else None,
            }
        )
    for r in rows:
        if r["special"]:
            r["few"] = True  # a weekend day is a special session, hatched as too few to read
    vals = [r["net"] for r in rows if r["net"] is not None]
    up = max([v for v in vals if v > 0], default=Decimal(0))
    down = max([-v for v in vals if v < 0], default=Decimal(0))
    span = (up + down) or Decimal(1)
    zero = float(up / span) * 100
    counted = [r for r in rows if r["net"] is not None and not r["few"]]
    worst = min(counted, key=lambda r: r["net"], default=None)
    for r in rows:
        r["worst"] = r is worst and r["net"] < 0
        if r["net"] is None:
            r["top"], r["height"], r["tone"] = zero, 0, "plain"
            continue
        size = float(abs(r["net"]) / span) * 100
        r["top"] = zero - size if r["net"] > 0 else zero
        r["height"] = max(size, 0.8)
        r["tone"] = formatting.tone(r["net"])
        r["short_fig"] = charts.short(r["net"])
    return {
        "rows": rows,
        "zero": zero,
        "few_at": mx.SMALL_SAMPLE_TRIPS,
        "clock": SM.hero_href("clock"),
        "worst": next((r["name"] for r in rows if r["worst"]), None),
    }


# ---------- Your focus ----------


def _edge_value(card: dict, factor) -> int | None:
    """The value his own better side names where its label carries one ("1–2 trades" → 2), as
    the closest chip at or under it; None where it names none."""
    better = max(card["sides"], key=lambda s: s.net)
    nums = [int(n) for n in re.findall(r"\d+", better.label)]
    if not nums:
        return None
    want = max(nums) if factor.key != "last_hour" else min(nums)
    fits = [v for v in factor.values if v <= want]
    return max(fits) if fits else None


LINK_CARRIES_VALUE = False
"""Whether "Make this my focus" also carries the rule's value. Off: Set a rule on main takes only
``factor=`` (and ``back=``), so he picks the value there. Turned on once the set-rule route
accepts ``value=``."""


def set_href(kind: str, back: str | None = None, value: int | None = None) -> str:
    """Set a rule, opened on this kind (``factor=``), the screen to return to, and the value only
    while ``LINK_CARRIES_VALUE`` is on."""
    q = f"/rules/set?factor={kind}"
    if back:
        q += f"&back={back}"
    if LINK_CARRIES_VALUE and value is not None and value in chips.FACTORS[kind].values:
        q += f"&value={value}"
    return q


def focus_options(card: dict | None, trips, rows: dict | None = None) -> list[dict]:
    """Up to three rules he could keep, each from one of his own findings, and only of a kind
    rules/ can check (``chips.FACTORS``). The first 30 minutes has no checkable kind, so it is
    not offered."""
    out = []
    if card and card.get("sides"):
        kinds = chips.HERO_KINDS.get(card.get("key") or "", ())
        f = chips.FACTORS[kinds[0]] if kinds else None
        value = _edge_value(card, f) if f is not None else None
        better = max(card["sides"], key=lambda s: s.net)
        # "N trades a day made ₹X" (signed): only a side counted in trades a day says it
        if f is not None and value is not None and better.label.endswith("trades"):
            if better.net > 0:
                out.append(
                    {
                        "from": "Your edge",
                        "words": f.words(value),
                        "kind": f.key,
                        "why": "trades_a_day",
                        "label": f"{better.label} a day",
                        "value": better.net,
                        "href": set_href(f.key, card.get("href"), value),
                    }
                )
    s = sizes(trips, rows)
    if s is not None and _rate(s.usual) > _rate(s.biggest):
        out.append(
            {
                "from": "Size",
                "words": f"Stay at {formatting.usual_size(s.usual_lots)} {_lots(s.usual_lots)}",
                "kind": "most_lots",
                "why": "size",
                "usual": f"{formatting.usual_size(s.usual_lots)} {_lots(s.usual_lots)}",
                "usual_rate": _rate(s.usual),
                "top": s.top,
                "top_rate": _rate(s.biggest),
                "href": set_href("most_lots", None, int(s.usual_lots)),
            }
        )
    return [o for o in out if o["kind"] in chips.FACTORS][:3]


def newest(current: list[dict]) -> dict | None:
    """The focus: of his standing rules in force (Your rules' current cards), the newest set."""
    if not current:
        return None
    return max(current, key=lambda v: (v["card"].rule.declared_at, v["card"].rule.id))


def focus_state(view: dict, last_file: date, imported: str) -> dict:
    """Focus set: the rule's own card from Your rules (its own counts), drawn as its last four
    weeks of Monday to Friday. Kept x of y counts the days with trades under it in the strip;
    after the line is the card's own, as Your rules prints it."""
    card: YR.Card = view["card"]
    marks = {m.day: m.state for m in card.marks}
    monday = last_file - timedelta(days=last_file.weekday()) - timedelta(weeks=FOCUS_WEEKS - 1)
    weeks = []
    for w in range(FOCUS_WEEKS):
        row = []
        for i in range(5):
            d = monday + timedelta(weeks=w, days=i)
            iso = d.isoformat()
            state = marks.get(iso, YR.NO_TRADES) if d <= last_file else "after"
            row.append({"iso": iso, "state": state, "label": f"{d:%a} {formatting.day(iso)}"})
        weeks.append(row)
    in_strip = [m for m in card.marks if monday.isoformat() <= m.day <= last_file.isoformat()]
    traded = [m for m in in_strip if m.state != YR.NO_TRADES]
    return {
        "words": card.rule.text,
        "weeks": weeks,
        "kept": sum(m.state == YR.KEPT for m in traded),
        "of": len(traded),
        "after_n": card.after.n,
        "after_net": card.after.net,
        "imported": imported,
    }


# ---------- Home's context ----------


def home_context(request, sess, trader, trips, imp) -> dict:
    """Everything the middle and the end band of Home read, built once, with the Start here
    group (``card``, the Your edge finding) read off the same hero groups, so the record and
    its groups are built once for the whole page."""
    from services.production.api import heroes as H
    from services.production.api import home_found as HF
    from services.production.api import home_groups as HG
    from services.production.api import routes_rules
    from services.production.api import scope_facts as SF
    from services.production.api import year_view as YV
    from services.production.api.routes_mirror import hero_groups, whole_record
    from services.production.charges import record as charge_record
    from services.production.ctr.intake import outcomes
    from services.production.mirror import loader
    from services.production.rules import adherence as A

    nets = SM.trade_nets(trips)
    same = mx.same_day_trips(trips) or trips
    only = {"same_day": "yes"} if len(same) < len(trips) else {}
    total = len(trips)
    # Home is his whole record (no report filter): the hero groups, the facts index and the
    # end band all read it, built once here.
    request.state.report_filter = None  # Home draws no report filter bar
    ctx = whole_record(sess, trader, trips, imp)
    groups = hero_groups(request, trips, imp, ctx)
    card = HG.start_here(groups)
    facts = SF.facts(ctx, imp)
    record = (trips, imp, ctx)
    # N and M through the one seam (home_found.for_home), on the record the hero screens read
    hero_record = H.Record(trips, imp, ctx, loader.expiries_for(sess, imp))
    found = HF.for_home(sess, trader, hero_record, facts)
    week = weekdays(same, nets, only)
    worst = week["worst"] if week else None
    fees = routes_rules._fees(sess, imp)
    counts = A.count(routes_rules._rules(sess, trader), trips, fees)
    current, _earlier = routes_rules._cards(
        sess, trader, counts, trips, nets, fees is not None or charge_record.known(sess, imp)
    )
    pick = newest(current)
    last_file = date.fromisoformat(max(t.trading_day for t in trips))
    today = YV.today()
    rows = process_rows(trips)
    # A record counted in contract-days has no single trades to say a habit, a trade's figure or
    # a trades-a-day option in: those wait for words of their own, as Recently's do.
    single = outcomes.unit_of(imp).single_trades
    return {
        "card": card,
        "habits": habits(pairs(record, facts), trips, nets, rows) if single else [],
        "works": working(groups, card, trips, nets) if single else [],
        "noticed": noticed(trips, nets, worst) if single else [],
        "weekday": week,
        "focus": focus_state(pick, last_file, formatting.local_day(imp.created_at))
        if pick
        else None,
        "focus_opts": [] if pick or not single else focus_options(card, trips, rows),
        "found": HF.band(
            facts,
            found,
            total,
            max(t.exit_ts.date() for t in trips),
            today,
            worst,
            YV.home_link_year(trips, today),
        ),
    }
