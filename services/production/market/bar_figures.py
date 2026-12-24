"""Bar figures, worked out off the web app and stored (TICKET-999).

Scope runs one app process on a one-vCPU, 512 MB droplet (ADR-007), so nothing here runs inside a
request. An upload records one pending row (``m.BarFigureJob``); the timer runs
``cli bar-figures`` after ``market-sync``; pages read what this stores.

**Per trade, in underlying points, in the trade's direction:**

* **reference:** the close of the entry minute. Never its open: measuring from the open counts the
  minute he bought in as skill (the rule of the 891 count, ``mirror/prior_minute.py``).
* **went your way:** the most favourable point from the minute after entry through the exit
  minute (the high when he needed it up, the low when down), less the reference; 0 at least.
* **went against you:** the same for the least favourable.
* **took:** the close of the exit minute (or the last bar before it) less the reference.
* A trade held overnight reads every day it spans. Points only, never rupees: an option's premium
  path isn't in the bars, and a rupee conversion would be a would-have figure (ruled 20 Nov).

**After you clicked:** the close at +1 ... +30 minutes after the entry minute, less the reference,
in his direction. A minute with no bar carries the last close; a path that reaches the session's
end stops there and is marked short. **The comparison** is one random moment per measured trade:
the same underlying, month and hour of day, at least 30 minutes from any of his entries, dealt
with the blind replay's seeding (``replay/blind.py``) from the trader and the import, so a page
never changes on reload.

**Counted, never dropped.** A trade with no single direction (``option_direction.of_legs``), no
series, a contract month the series doesn't follow, or a day not in yet is stored with its reason.

**Crude near the roll.** The crude series is MCX's near month (``ROLL_CONVENTION``): the nearest
unexpired future, whose last day is MCX's own, read from the CRUDEOIL profile's listed days
(``prior_minute.crude_future_expiry``; 2026's ran from the 16th to the 21st). A month the list
does not hold keeps the series' older convention, the 19th or the working day before (holidays
from ``mcx_sessions.yaml``, read from 25 Dec 2025, its ``calendar_from``, so an older 19th on a
holiday is not moved: the 2021-2023 lines in it are the in-sample session check's). A crude
option or future on any other month moves against a different contract, about 23 points away
(TICKET-893), and is left out. Gold and silver have no contract-month rule here yet, so their
trades are left out with that reason rather than measured against a month they may not follow.

**Stock days on request.** A stock's day the store lacks is asked for in ``market_day_request``;
the next ``market-sync`` fetches it and the next run here fills the trade in. Indices and
commodities are never asked for: they are kept whole.

**One import at a time, and let go between them.** The database has one writer at a time, and
a page that writes (a sign-up, an upload, the row ``/admin`` adds on a visit) waits for it. So
``work`` works an import out before it writes anything, and ``run`` commits after each import:
the lock is held for one import's writes, never the whole run. A run takes at most
``max_imports`` imports and starts none once ``max_seconds`` are spent; the rest are left
pending for the next run (``deploy/scope-market.service`` sets both). An import done while an
underlying it trades had no series at all is set pending again once that series is in, so the
trade is filled in with no re-upload.
"""

from __future__ import annotations

import json
import random
import time as timer
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import TypedDict, cast

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from services.production.db import models as m
from services.production.market import left_on_table as lot
from services.production.market import sync
from services.production.market.stored_reasons import (  # the words it stores
    NO_DAY,
    NO_DIRECTION,
    NO_ENTRY_BAR,
    NO_SERIES,
    WAITING_FOR_DAY,
)
from services.production.mirror import loader
from services.production.mirror import prior_minute as pm
from services.production.prices import layer
from services.production.replay import blind
from services.shared import option_direction as od
from services.shared.market import (
    series as ms,  # noqa: F401 - a test patches bar_figures.ms.load_calendar for mcx_closed
)
from services.shared.schemas.ctr_v1 import Direction, OptionType, Segment

IST = timezone(timedelta(hours=5, minutes=30))
HORIZON = 30
FAINT = 200
KEEP_AWAY_MINUTES_MINUS_ONE = blind.KEEP_AWAY_MINUTES - 1  # a moment 30 minutes away is allowed
MEASURE = "bar figures v1 (TICKET-999)"
PENDING, WAITING, DONE = "pending", "waiting", "done"
LEFT = "left"  # not reached in this run: still pending or waiting, for the next

MONTH, NO_MONTH, NO_MONTH_RULE = (r.value for r in pm.MONTH_REASONS)  # the rule is prior_minute's

NEAR_MONTH_SERIES, MONTHLY_FUTURES = pm.NEAR_MONTH_SERIES, pm.MONTHLY_FUTURES
crude_future_expiry, near_month, mcx_closed = pm.crude_future_expiry, pm.near_month, pm.mcx_closed


# ---------- what is measured ----------


@dataclass(frozen=True)
class Leg:
    exchange: str
    symbol: str
    segment: str  # EQ, FUT or OPT
    direction: str  # LONG (bought) or SHORT (sold)
    option_type: str | None
    strike: Decimal | None
    quantity: int
    expiry: date | None
    entry_ts: datetime
    exit_ts: datetime
    exit_price: Decimal | None = None  # what he got on the way out, for the post-exit excursion


@dataclass(frozen=True)
class Position:
    trip_id: str
    legs: tuple[Leg, ...]

    @property
    def entry_ts(self) -> datetime:
        return min(leg.entry_ts for leg in self.legs)

    @property
    def exit_ts(self) -> datetime:
        return max(leg.exit_ts for leg in self.legs)


@dataclass(frozen=True)
class Measured:
    trip_id: str
    underlying: str | None
    direction: int  # +1 needs the market up, -1 down, 0 no single direction
    entry_minute: datetime | None
    reason: str | None = None
    way: Decimal | None = None
    against: Decimal | None = None
    took: Decimal | None = None
    path: tuple[Decimal, ...] = ()
    short: bool = False
    after_exit: tuple[Decimal, ...] = ()
    """The close at +1 ... +30 minutes after the exit minute, less the exit's close, in his
    direction; index 0 is the exit itself. Cut at the session end, like ``path``."""
    waiting: tuple[date, ...] = ()
    days_read: tuple[tuple[str, str], ...] = ()


class _Base(TypedDict):
    """The fields every ``Measured`` from ``measure`` starts with."""

    trip_id: str
    underlying: str | None
    direction: int
    entry_minute: datetime | None


@dataclass(frozen=True)
class RandomPath:
    underlying: str
    moment: datetime
    direction: int
    path: tuple[Decimal, ...]
    short: bool


@dataclass(frozen=True)
class Summary:
    underlying: str
    measured: int
    randoms: int
    his_median: tuple[Decimal | None, ...]
    his_q25: tuple[Decimal | None, ...]
    his_q75: tuple[Decimal | None, ...]
    random_median: tuple[Decimal | None, ...]
    random_lo: tuple[Decimal | None, ...]
    random_hi: tuple[Decimal | None, ...]
    faint: tuple[tuple[Decimal, ...], ...]


def minute(ts: datetime) -> datetime:
    """The minute a time falls in, as the series stamps it: IST, naive, start of the minute."""
    return ts.astimezone(IST).replace(tzinfo=None, second=0, microsecond=0)


def direction(position: Position) -> int:
    """+1, -1 or 0 by the shared rule, read from the stored legs."""
    legs = [
        SimpleNamespace(
            segment=Segment(leg.segment),
            direction=Direction(leg.direction),
            strike=leg.strike,
            option_type=OptionType(leg.option_type) if leg.option_type else None,
            quantity=leg.quantity,
            expiry=leg.expiry,
        )
        for leg in position.legs
    ]
    try:
        answer = od.of_legs(legs)
    except ValueError:
        return 0
    return {od.Underlying.LONG: 1, od.Underlying.SHORT: -1}.get(answer, 0)


def _path(
    series, start: datetime, ref: Decimal, sign: int, ends: time
) -> tuple[tuple[Decimal, ...], bool]:
    out, last = [Decimal(0)], ref
    for k in range(1, HORIZON + 1):
        t = start + timedelta(minutes=k)
        if t.date() != start.date() or t.time() >= ends:
            return tuple(out), True
        bar = series.bar(t)
        if bar is not None:
            last = bar.close
        out.append((last - ref) * sign)
    return tuple(out), False


def _span(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def contract_months(position: Position) -> frozenset[tuple[int, int] | None]:
    """The (year, month) of each leg's contract, None for a leg whose expiry isn't known."""
    return frozenset(
        (leg.expiry.year, leg.expiry.month) if leg.expiry else None for leg in position.legs
    )


def measure(
    position: Position, prices: layer.Prices, *, closed: frozenset[date] | None = None
) -> Measured:
    """One position's figures, or the reason it has none."""
    first = position.legs[0]
    underlying = prices.underlying_of(first.exchange, first.symbol)
    entry, exit_ = minute(position.entry_ts), minute(position.exit_ts)
    sign = direction(position)
    base: _Base = {
        "trip_id": position.trip_id,
        "underlying": underlying,
        "direction": sign,
        "entry_minute": entry,
    }
    if underlying is None:
        return Measured(**base, reason=NO_SERIES)
    if sign == 0:
        return Measured(**base, reason=NO_DIRECTION)
    wrong_month = pm.month_reason(underlying, contract_months(position), entry.date(), closed)
    if wrong_month is not None:
        return Measured(**base, reason=wrong_month.value)

    series = prices.series(underlying)
    stock = underlying not in sync.KEPT_WHOLE
    ends = (entry.date(), exit_.date())
    if series is None:
        if stock:
            return Measured(**base, reason=WAITING_FOR_DAY, waiting=tuple(sorted(set(ends))))
        return Measured(**base, reason=NO_SERIES)
    if not isinstance(series, layer.DaySeries):  # a synthetic fixture series: every day is there
        held = covers = lambda day: series.covers(day)
    else:
        held, covers = series.held, series.manifest.covers
    missing = [d for d in sorted(set(ends)) if not held(d) and (stock or not covers(d))]
    if missing:
        return Measured(**base, reason=WAITING_FOR_DAY, waiting=tuple(missing))
    for d in _span(entry.date(), exit_.date()):
        problem = series.problem(d) if isinstance(series, layer.DaySeries) else ""
        if problem:
            return Measured(**base, reason=problem)

    ref_bar = series.bar(entry)
    if ref_bar is None:
        return Measured(**base, reason=NO_ENTRY_BAR)
    ref = ref_bar.close
    hi = lo = last = ref
    read: list[tuple[str, str]] = []
    for d in _span(entry.date(), exit_.date()):
        if isinstance(series, layer.DaySeries):
            if not series.held(d):
                continue
            read.append((d.isoformat(), series.manifest.days[d.isoformat()].sha256))
            minutes = series.minutes(d)
        else:
            minutes = [
                t
                for t in (
                    datetime.combine(d, time()) + timedelta(minutes=i) for i in range(24 * 60)
                )
                if series.bar(t) is not None
            ]
        for t in minutes:
            if entry < t <= exit_:
                bar = series.bar(t)
                assert bar is not None  # t is one of the day's minutes that have a bar
                hi, lo, last = max(hi, bar.high), min(lo, bar.low), bar.close
    up, down = hi - ref, ref - lo
    way, against = (up, down) if sign > 0 else (down, up)
    ends_at = prices.session(underlying)[1]
    path, short = _path(series, entry, ref, sign, ends_at)
    after_exit, _cut = _path(series, exit_, last, sign, ends_at)
    return Measured(
        **base,
        way=max(way, Decimal(0)),
        against=max(against, Decimal(0)),
        took=(last - ref) * sign,
        path=path,
        short=short,
        after_exit=after_exit,
        days_read=tuple(read),
    )


def day_range(prices: layer.Prices, underlying: str, day: date) -> tuple[Decimal, str] | None:
    """How far the market moved on ``day``: the session's highest high less its lowest low, in
    points, read from that one day file, with its sha256; None without a clean day file."""
    series = prices.series(underlying)
    if not isinstance(series, layer.DaySeries) or not series.held(day) or series.problem(day):
        return None
    bars = [b for b in (series.bar(t) for t in series.minutes(day)) if b is not None]
    if not bars:
        return None
    return max(b.high for b in bars) - min(b.low for b in bars), series.manifest.days[
        day.isoformat()
    ].sha256


def day_ranges(
    positions: list[Position], prices: layer.Prices
) -> dict[tuple[str, str], tuple[Decimal, str]]:
    """Each (underlying, day) a position was opened on and its range. A trade left out of the
    figures (a crude contract month, no single direction) still gives its day a range: the range is
    the series' day, not the trade's."""
    out: dict[tuple[str, str], tuple[Decimal, str]] = {}
    for p in positions:
        first = p.legs[0]
        underlying = prices.underlying_of(first.exchange, first.symbol)
        if underlying is None:
            continue
        day = minute(p.entry_ts).date()
        key = (underlying, day.isoformat())
        if key not in out:
            got = day_range(prices, underlying, day)
            if got is not None:
                out[key] = got
    return out


# ---------- the minute before entry (TICKET-899) ----------

MONTH_REASONS = (MONTH, NO_MONTH, NO_MONTH_RULE)
"""A crude, gold or silver trade the near-month series doesn't follow is left out of the prior
minute's counts for the same reason it is left out of the paths: its price isn't this series'.
The rule itself is ``prior_minute.month_reason``; these are its words, as stored."""


def prior_minute_json(position: Position, measured: Measured, prices: layer.Prices) -> str:
    """One position's reading for the prior-minute page, as JSON: the market's sign in the minute
    before entry and after it, or why there is none (891's ``read_trip``). Stored beside the
    trade's other bar figures; the page counts them, with the shuffle band, when it is built.

    The entry time is passed as it is stored, with its zone: ``read_trip`` refuses a naive one
    (on purpose) and the machine's zone is never attached to get past that."""
    first = position.legs[0]
    underlying = prices.underlying_of(first.exchange, first.symbol)
    entry = pm.Entry(
        position.trip_id,
        underlying,
        position.entry_ts,
        measured.direction or None,
        contract_months(position),
    )
    # layer's series hand back layer.Bar (Decimal prices); prior_minute only subtracts closes
    # and takes the sign, which a Decimal close does as a float one would
    series = cast("dict[str, pm.MinuteBars]", prices.for_count([underlying] if underlying else []))
    moved = pm.prior_minute_move(entry, series)
    if (
        moved in pm.MONTH_REASONS
    ):  # the trade's contract isn't the series': left out, as for the paths
        # only Reason members are in MONTH_REASONS
        return json.dumps(
            {"v": 1, "d": measured.direction or None, "m": cast(pm.Reason, moved).value}
        )
    return json.dumps(pm.stored_of(pm.read_trip(entry, series)))


def read_of(trip_id: str, stored: dict) -> pm.TripRead:
    """A stored reading as 891's count reads it."""
    return pm.read_of_stored(trip_id, stored)


# ---------- the comparison ----------


def random_paths(measured: list[Measured], prices: layer.Prices, *, key: str) -> list[RandomPath]:
    """One random moment per measured trade: same underlying, month and hour, away from his
    entries."""
    rng = random.Random(f"{blind.SEED}:{key}")
    taken = [x for x in measured if x.reason is None]
    near: dict[str, set[datetime]] = defaultdict(set)
    for x in taken:
        # a measured trade (no reason) has both: measure() returns early without them
        assert x.underlying is not None and x.entry_minute is not None
        for k in range(-KEEP_AWAY_MINUTES_MINUS_ONE, KEEP_AWAY_MINUTES_MINUS_ONE + 1):
            near[x.underlying].add(x.entry_minute + timedelta(minutes=k))
    pools: dict[tuple, list[datetime]] = {}
    out: list[RandomPath] = []
    for x in taken:
        # as above; and measure() found this series, which prices keeps once opened
        assert x.underlying is not None and x.entry_minute is not None
        series = prices.series(x.underlying)
        assert series is not None
        group = (x.underlying, x.entry_minute.year, x.entry_minute.month, x.entry_minute.hour)
        if group not in pools:
            month = f"{group[1]:04d}-{group[2]:02d}"
            days = sorted(
                k
                for k in getattr(series, "manifest", SimpleNamespace(days={})).days
                if k[:7] == month
            )
            pools[group] = [
                t
                for k in days
                for t in series.minutes(date.fromisoformat(k))
                if t.hour == group[3] and t not in near[x.underlying]
            ]
        pool = pools[group]
        if not pool:
            continue
        moment = rng.choice(pool)
        at = series.bar(moment)
        assert at is not None  # the pool is built from the series' own minutes with a bar
        path, short = _path(series, moment, at.close, x.direction, prices.session(x.underlying)[1])
        out.append(RandomPath(x.underlying, moment, x.direction, path, short))
    return out


def _quantile(values: list[Decimal], q: Decimal) -> Decimal | None:
    if not values:
        return None
    v = sorted(values)
    pos = (len(v) - 1) * q
    low = int(pos)
    high = min(low + 1, len(v) - 1)
    return v[low] + (v[high] - v[low]) * (pos - low)


def _at(paths: list[tuple[Decimal, ...]], q: Decimal) -> tuple[Decimal | None, ...]:
    return tuple(_quantile([p[k] for p in paths if len(p) > k], q) for k in range(HORIZON + 1))


def evenly(items: list, k: int) -> list:
    """Up to k items, chosen evenly through the list: never the best or the worst."""
    n = len(items)
    if n <= k:
        return list(items)
    picks = sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})
    return [items[i] for i in picks]


def summarise(underlying: str, measured: list[Measured], randoms: list[RandomPath]) -> Summary:
    his = [x.path for x in measured if x.reason is None and x.underlying == underlying]
    rand = [r.path for r in randoms if r.underlying == underlying]
    return Summary(
        underlying=underlying,
        measured=len(his),
        randoms=len(rand),
        his_median=_at(his, Decimal("0.5")),
        his_q25=_at(his, Decimal("0.25")),
        his_q75=_at(his, Decimal("0.75")),
        random_median=_at(rand, Decimal("0.5")),
        random_lo=_at(rand, Decimal("0.025")),
        random_hi=_at(rand, Decimal("0.975")),
        faint=tuple(evenly(his, FAINT)),
    )


# ---------- the job ----------


def _text(value: Decimal | None) -> str | None:
    return None if value is None else f"{value.normalize():f}"


def _series_json(values) -> str:
    return json.dumps([_text(v) for v in values])


def positions_of(sess: Session, imp: m.Import) -> list[Position]:
    """The import's trips as positions, grouped the way the loader groups them."""
    rows = sess.scalars(
        select(m.Trip).where(m.Trip.import_id == imp.id).order_by(m.Trip.entry_ts)
    ).all()
    try:
        expiries = loader.expiries_for(sess, imp)
    except (KeyError, ValueError):
        expiries = {}
    grouped: dict[object, list[m.Trip]] = {}
    for row in rows:
        grouped.setdefault(row.position_id or row.id, []).append(row)
    out = []
    for legs in grouped.values():
        out.append(
            Position(
                trip_id=legs[0].position_id or legs[0].trip_id,
                legs=tuple(
                    Leg(
                        exchange=r.exchange or "",
                        symbol=r.symbol or "",
                        segment=r.segment or "EQ",
                        direction=r.direction or "LONG",
                        option_type=r.option_type,
                        strike=r.strike,
                        quantity=r.quantity or 1,
                        expiry=expiries.get(loader.expiry_key(loader._line(r))),
                        # a stored trip always has both times (a checked round trip)
                        entry_ts=cast(datetime, r.entry_ts),
                        exit_ts=cast(datetime, r.exit_ts),
                        exit_price=r.exit_price,
                    )
                    for r in legs
                ),
            )
        )
    return out


def _ask_for_days(
    sess: Session, measured: list[Measured], now: datetime
) -> tuple[dict[tuple[str, str], str], list[m.MarketDayRequest]]:
    """Every stock day a trade is waiting on: each day's request status, and the requests to add
    for days not yet asked for. Reads only; ``work`` adds them with its other writes."""
    status: dict[tuple[str, str], str] = {}
    new: list[m.MarketDayRequest] = []
    for x in measured:
        if x.reason != WAITING_FOR_DAY or x.underlying in sync.KEPT_WHOLE:
            continue
        # a trade waiting for a day has its underlying: measure() names it before waiting
        assert x.underlying is not None
        for day in x.waiting:
            k = (x.underlying, day.isoformat())
            if k in status:
                continue
            req = sess.scalars(
                select(m.MarketDayRequest).where(
                    m.MarketDayRequest.underlying == k[0], m.MarketDayRequest.trading_day == k[1]
                )
            ).first()
            if req is None:
                req = m.MarketDayRequest(
                    underlying=k[0],
                    trading_day=k[1],
                    requested_at=now,
                    status=sync.WAITING,
                    tries=0,
                )
                new.append(req)
            status[k] = req.status
    return status, new


def work(
    sess: Session,
    job: m.BarFigureJob,
    prices: layer.Prices,
    *,
    now: datetime,
    closed: frozenset[date],
    code_version: str,
) -> str:
    """Work out one import's figures and store them. Returns the job's new state.

    Everything is worked out first and written last, so the write lock is taken only for the
    writes; ``run`` commits them."""
    imp = sess.get(m.Import, job.import_id)
    assert imp is not None  # job.import_id is a NOT NULL foreign key to import
    positions = positions_of(sess, imp)
    measured = [measure(p, prices, closed=closed) for p in positions]
    asked, requests = _ask_for_days(sess, measured, now)
    settled = []
    for x in measured:
        if (
            x.reason == WAITING_FOR_DAY
            and x.underlying not in sync.KEPT_WHOLE
            # a waiting trade has its underlying (see _ask_for_days)
            and all(
                asked.get((cast(str, x.underlying), d.isoformat())) == sync.GAVE_UP
                for d in x.waiting
            )
        ):
            x = Measured(x.trip_id, x.underlying, x.direction, x.entry_minute, reason=NO_DAY)
        settled.append(x)
    randoms = random_paths(settled, prices, key=f"bars:{imp.trader_id}:{imp.id}")
    ranges = sorted(day_ranges(positions, prices).items())
    by_trip = {p.trip_id: p for p in positions}
    left = {p.trip_id: lot.of_position(p, prices, closed=closed) for p in positions}
    prior = {x.trip_id: prior_minute_json(by_trip[x.trip_id], x, prices) for x in settled}
    # a measured trade (no reason) always has its underlying
    summaries = [
        summarise(underlying, settled, randoms)
        for underlying in sorted({cast(str, x.underlying) for x in settled if x.reason is None})
    ]

    # the writes, from here to run's commit
    sess.add_all(requests)
    for model in (m.BarTradeFigure, m.BarPathSummary, m.BarDayRange):
        sess.execute(delete(model).where(model.import_id == imp.id))
    for (underlying, day), (points, sha) in ranges:
        sess.add(
            m.BarDayRange(
                import_id=imp.id,
                underlying=underlying,
                day=day,
                range_points=_text(points),
                sha256=sha,
            )
        )
    for x in settled:
        sess.add(
            m.BarTradeFigure(
                import_id=imp.id,
                trip_id=x.trip_id,
                underlying=x.underlying,
                reason=x.reason,
                way=_text(x.way),
                against=_text(x.against),
                took=_text(x.took),
                path=_series_json(x.path) if x.path else None,
                short=x.short,
                after_exit=_series_json(x.after_exit) if x.after_exit else None,
                prior_minute=prior[x.trip_id],
                left_on_table=_text(left[x.trip_id].rupees),
                left_reason=left[x.trip_id].reason,
            )
        )
    for s in summaries:
        sess.add(
            m.BarPathSummary(
                import_id=imp.id,
                underlying=s.underlying,
                measured=s.measured,
                randoms=s.randoms,
                his_median=_series_json(s.his_median),
                his_q25=_series_json(s.his_q25),
                his_q75=_series_json(s.his_q75),
                random_median=_series_json(s.random_median),
                random_lo=_series_json(s.random_lo),
                random_hi=_series_json(s.random_hi),
                faint=json.dumps([[_text(v) for v in p] for p in s.faint]),
            )
        )

    waiting = sorted(
        {(x.underlying, d) for x in settled if x.reason == WAITING_FOR_DAY for d in x.waiting}
    )
    days: dict[str, dict[str, str]] = defaultdict(dict)
    for x in settled:
        for day, sha in x.days_read:
            days[cast(str, x.underlying)][day] = sha  # days are read only once it is named
    job.state = WAITING if waiting else DONE
    job.waiting_days = len(waiting)
    job.updated_at = now
    job.provenance = json.dumps(
        {
            "code_version": code_version,
            "measure": MEASURE,
            "underlying_map": prices.mapping.version,
            "not_measured": dict(Counter(x.reason for x in settled if x.reason)),
            "days": days,
        },
        sort_keys=True,
    )
    sess.flush()
    return job.state


def reopen_seeded(sess: Session, prices: layer.Prices) -> int:
    """Set pending again every done import holding a trade stored with no series, for an
    underlying whose series is now in. Commits; returns how many."""
    rows = sess.execute(
        select(m.BarFigureJob.id, m.BarTradeFigure.underlying)
        .join(m.BarTradeFigure, m.BarTradeFigure.import_id == m.BarFigureJob.import_id)
        .where(
            m.BarFigureJob.state == DONE,
            m.BarTradeFigure.reason == NO_SERIES,
            m.BarTradeFigure.underlying.is_not(None),
        )
        .distinct()
    ).all()
    seeded = {u for u in {u for _job, u in rows} if prices.series(cast(str, u)) is not None}
    ids = sorted({job for job, u in rows if u in seeded})
    if ids:
        sess.execute(update(m.BarFigureJob).where(m.BarFigureJob.id.in_(ids)).values(state=PENDING))
        sess.commit()
    return len(ids)


def run(
    sess: Session,
    prices: layer.Prices | None = None,
    *,
    now: datetime,
    closed: frozenset[date] | None = None,
    code_version: str | None = None,
    max_imports: int | None = None,
    max_seconds: float | None = None,
    clock=timer.monotonic,
) -> dict[str, int]:
    """Pending imports, then waiting ones (the longest-waiting first), one at a time, each
    committed before the next starts. Stops after ``max_imports``, or before starting one once
    ``max_seconds`` have passed; at least one is always taken. Returns how many ended in each
    state, and under ``LEFT`` how many were not reached."""
    started = clock()
    prices = prices or layer.Prices()
    closed = mcx_closed() if closed is None else closed
    if code_version is None:
        from services.production.api import version

        code_version = version.describe(Path(__file__).resolve().parent, dirty=True)
    reopen_seeded(sess, prices)
    jobs = sess.scalars(
        select(m.BarFigureJob)
        .where(m.BarFigureJob.state.in_((PENDING, WAITING)))
        .order_by(
            m.BarFigureJob.state != PENDING,
            m.BarFigureJob.updated_at.nulls_first(),
            m.BarFigureJob.id,
        )
    ).all()
    counts: Counter = Counter()
    for i, job in enumerate(jobs):
        if i and (
            (max_imports is not None and i >= max_imports)
            or (max_seconds is not None and clock() - started >= max_seconds)
        ):
            counts[LEFT] = len(jobs) - i
            break
        counts[work(sess, job, prices, now=now, closed=closed, code_version=code_version)] += 1
        sess.commit()
    return dict(counts)
