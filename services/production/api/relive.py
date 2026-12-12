"""Re-live one of his own trades, bar by bar, with the future hidden.

Blind replay (924) mixes his entries with random moments to test his selection. This is the
other half: one trade he remembers, seen again without knowing how it went, and one tap at the
end, "Would you take it again?", kept on that trade as a Journal answer (``fields.CHOICES``'s
"again"), stamped after close by ``fields.record`` like every answer, and never counted against
the trade's result (``fields.COUNTED`` leaves it out).

**What a step sends, and nothing more.** Step ``n`` is the bars that closed before his entry
minute and ``n`` more, in the day's order. The page gets those bars and only those: the chart's
price range is theirs, the last bar's figures are the last shown, and his exit, its time and its
mark, appear only once its bar is on screen. The day's later bars are read here, never sent. No
rupee figure is shown at any step.

**Which bars.** The underlying's stored one-minute bars for the day (997's day files, through the
prices layer), never the option's premium: expired contracts aren't served, and the underlying is
what is stored. A day file not held, or one that fails its hash, offers no re-live, and so does a
synthetic series: those bars are made, not stored. A trade closed on a later day isn't offered
either, because its exit bar isn't in that day's file.

**Old trades only.** ``OLD_AFTER_DAYS`` is the cutoff, written here and on the page, in 924's
words. 924's own cutoff (``blind.OLD_AFTER_DAYS``) is longer because there memory would
contaminate a count; here it only has to be long enough that the chart isn't remembered.

Drawn with the market chart's ``draw`` (1000), one-minute candles: the one day chart on the
market, not a second one.
"""

# TICKET-1162
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from markupsafe import Markup

from services.production.api import market_chart as MC
from services.production.journal import recency
from services.production.prices import layer

OLD_AFTER_DAYS = 30
"""A trade is re-lived only once more than this many days have passed: a recent chart is
remembered (the re-live ticket's gate). Stated on the page."""
FIELD = "again"
"""The Journal field the end of a re-live asks (fields.CHOICES)."""
WINDOW_BARS = 60
"""While stepping, the chart draws only the latest this many bars, ending at the bar on screen:
a whole day of one-minute candles is about a pixel each at 390 px. "Show the rest of the day"
draws the whole day. Bars before the window aren't sent either."""
ONE = 1  # minutes in a bar


@dataclass(frozen=True)
class Trade:
    trip_id: str
    instrument: str
    underlying: str | None
    day: date
    entry: datetime  # his entry's minute, naive IST, as the day file stamps its bars
    exit: datetime


@dataclass(frozen=True)
class Step:
    bar: int  # bars shown after the ones before his entry
    candles: list[MC.Candle]
    svg: Markup | None
    last: MC.Candle | None
    exit_reached: bool
    next_bar: int | None  # the step "Next bar" opens, None at the day's last bar
    rest: int | None  # the step that shows the rest of the day, once his exit is on screen
    whole: bool  # the whole day drawn, not the window
    earlier: bool  # bars before the window were left off the chart
    entry_at: str  # his entry's minute, as written on the page
    exit_at: str | None  # his exit's, once its bar is on screen; None before
    last_at: str | None  # the last bar on screen's


def today() -> date:
    return recency.today()


def old_enough(day: date, on: date) -> bool:
    return (on - day).days > OLD_AFTER_DAYS


def _minute(ts: datetime) -> datetime:
    return ts.astimezone(MC.IST).replace(tzinfo=None, second=0, microsecond=0)


def trade_of(trip, underlying: str | None) -> Trade | None:
    """The trade as the re-live reads it, from the Mirror's trip; None when it closed on a later
    day (its exit bar isn't in that day's file)."""
    entry, exit_ = _minute(trip.entry_ts), _minute(trip.exit_ts)
    if entry.date() != exit_.date():
        return None
    instrument = trip.lines[0].instrument if trip.lines else trip.symbol
    return Trade(trip.trip_id, instrument, underlying, entry.date(), entry, exit_)


def stored(prices: layer.Prices, trade: Trade) -> layer.DaySeries | None:
    """The underlying's stored bars for the trade's day, when there are enough of them to re-live
    it: at least one bar before his entry and one from his entry to his exit. Otherwise None."""
    if not trade.underlying:
        return None
    series = prices.series(trade.underlying)
    if (
        not isinstance(series, layer.DaySeries)
        or not series.held(trade.day)
        or series.problem(trade.day)
    ):
        return None
    minutes = series.minutes(trade.day)
    before = sum(1 for t in minutes if t < trade.entry)
    through_exit = sum(1 for t in minutes if t <= trade.exit)
    return series if 0 < before < through_exit else None


def href(journal_id: int, trade: Trade | None, prices: layer.Prices, on: date) -> str | None:
    """The card's link, or None: shown only for an old trade whose day has stored bars."""
    if trade is None or not old_enough(trade.day, on) or stored(prices, trade) is None:
        return None
    return f"/journals/{journal_id}/relive/{trade.trip_id}"


def step(
    series: layer.DaySeries, trade: Trade, bar: int, opens, ends, *, whole: bool = False
) -> Step:
    """What step ``bar`` shows. Only the bars on screen are put in it: while stepping, the latest
    WINDOW_BARS of them; ``whole``, once his exit is on screen, the whole day.

    ``whole`` is honoured only when step ``bar`` itself has his exit on screen (the step that
    offers "Show the rest of the day"). Before that it is ignored, and the step is drawn exactly
    as without it: an address typed by hand never draws a bar after the one on screen."""
    minutes = series.minutes(trade.day)
    before = sum(1 for t in minutes if t < trade.entry)
    through_exit = sum(1 for t in minutes if t <= trade.exit)
    last_step = len(minutes) - before
    bar = max(0, min(bar, last_step))
    whole = whole and before + bar >= through_exit
    if whole:
        bar = last_step
    shown = minutes[: before + bar]
    reached = len(shown) >= through_exit
    first = 0 if whole else max(0, len(shown) - WINDOW_BARS)
    candles = [
        MC.Candle(t, b.open, b.high, b.low, b.close) for t in shown[first:] if (b := series.bar(t))
    ]
    marks = []
    if before - 1 >= first:  # his entry, while the bar before it is drawn
        marks.append(
            MC.Mark(
                1, "in", trade.entry, candles[before - 1 - first].close, "plain", anchor="trade-1"
            )
        )
    if reached and through_exit - 1 >= first:
        marks.append(
            MC.Mark(
                1,
                "out",
                trade.exit,
                candles[through_exit - 1 - first].close,
                "plain",
                anchor="trade-1",
            )
        )
    row = MC.Row(
        number=1,
        trip_id=trade.trip_id,
        instrument=trade.instrument,
        entry=f"{trade.entry:%H:%M}",
        exit=f"{trade.exit:%H:%M}" if reached else "",
        note=None,
        marks=list(marks),
        anchor="trade-1",
    )
    if not whole and candles:
        # The window's own time axis: from its first bar to the latest thing drawn, so a candle
        # is wide enough to read and no minute after the bar on screen is on the axis.
        opens = candles[0].start.time()
        ends = max([candles[-1].start] + [mk.at for mk in marks]).time()
    svg = MC.draw(candles, [row], marks, trade.day, opens, ends, minutes=ONE) if candles else None
    return Step(
        bar=bar,
        candles=candles,
        svg=svg,
        last=candles[-1] if candles else None,
        exit_reached=reached,
        next_bar=bar + 1 if bar < last_step else None,
        rest=last_step if reached and not whole else None,
        whole=whole,
        earlier=first > 0,
        entry_at=f"{trade.entry:%H:%M}",
        exit_at=f"{trade.exit:%H:%M}" if reached else None,
        last_at=f"{candles[-1].start:%H:%M}" if candles else None,
    )
