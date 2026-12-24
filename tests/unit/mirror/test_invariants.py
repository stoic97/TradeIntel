"""Rules that must always hold, over generated tradebooks.

Each is a property production can fail: two parts of the code that must agree about one number,
read from different paths (a day against the whole, a broker against the combined page, the same
book read in another order). None restates how net is worked out.

Held here: days add up to the whole; books add up to the whole; same-day plus held is every
closed trade; each broker's figures add up to the combined page (definitions 18); shuffling the
rows changes nothing; a zero-result trade changes the counts and nothing else; fills in any
order, or split across two uploads, pair into the same trips.

Not held yet, and said so on the ticket: gross - charges = net through the charges code (needs the
charges slice); one figure key printing one value on every page, and a figure that opens trades
equal to the sum it opens as printed (the page-reading tests already pin the second).
"""

from __future__ import annotations

import random
from dataclasses import replace
from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from services.production.mirror import across_brokers as ab
from services.production.mirror import metrics as mx
from tests.helpers import generated_trips as gen

RUN = settings(max_examples=200, deadline=None, suppress_health_check=list(HealthCheck))


def _net(trips) -> Decimal:
    return sum((t.net for t in trips), Decimal(0))


@RUN
@given(gen.trips())
def test_the_days_add_up_to_the_whole(trips):
    days = mx.daily_series(trips)
    assert sum((d.net for d in days), Decimal(0)) == _net(trips)
    assert sum(d.trips for d in days) == len(trips)


@RUN
@given(gen.trips())
def test_the_books_add_up_to_the_whole(trips):
    books: dict[str, list[mx.Trip]] = {}
    for t in trips:
        books.setdefault(mx.trade_book(t), []).append(t)
    assert sum((_net(ts) for ts in books.values()), Decimal(0)) == _net(trips)
    assert sum(len(ts) for ts in books.values()) == len(trips)


@RUN
@given(gen.trips())
def test_same_day_and_held_are_every_closed_trade(trips):
    same, held = mx.same_day_trips(trips), mx.held_past_day(trips)
    assert len(same) + held.count == len(trips)
    assert _net(same) + held.net == _net(trips)
    assert {t.trip_id for t in same}.isdisjoint(t.trip_id for t in held.trips)


@RUN
@given(st.lists(gen.trips(min_size=1, max_size=8), min_size=2, max_size=3))
def test_each_brokers_figures_add_up_to_the_combined_page(books):
    records = [
        ab.BrokerRecord(key=f"b{i}", name=f"Broker{i}", trips=tuple(ts))
        for i, ts in enumerate(books)
    ]
    combined = ab.combine(records)
    own = [ab.counted_of(r.trips) for r in records]
    assert combined.whole() == sum((_net(c) for c in own), Decimal(0))
    for day in combined.days():
        owned = sum((d.net for c in own for d in mx.daily_series(c) if d.trading_day == day.trading_day), Decimal(0))
        assert day.net == owned, day.trading_day
    assert sum((_net(ts) for ts in combined.books().values()), Decimal(0)) == combined.whole()
    assert len(combined.counted) + len(combined.held) == sum(len(r.trips) for r in records)
    for r in records:
        want = sum((t.gross - t.net for t in r.trips), Decimal(0))
        assert combined.charges_by_broker()[r.name] == want


def _figures(trips):
    same = mx.same_day_trips(trips)
    fall = mx.fall_from_peak(trips)
    return (
        mx.strike_rate(same),
        mx.break_even(same),
        mx.daily_series(trips),
        mx.held_past_day(trips).count,
        (fall.amount, fall.from_day, fall.to_day, fall.days_below, fall.back_day),
        mx.biggest_drop(trips).value,
    )


@RUN
@given(gen.trips(), st.randoms(use_true_random=False))
def test_shuffling_the_rows_changes_nothing(trips, rng: random.Random):
    shuffled = list(trips)
    rng.shuffle(shuffled)
    assert _figures(shuffled) == _figures(trips)


@RUN
@given(gen.trips(min_size=1), st.data())
def test_a_zero_result_trade_changes_the_counts_and_nothing_else(trips, data):
    day = data.draw(st.sampled_from(sorted({t.trading_day for t in trips})))
    template = next(t for t in trips if t.trading_day == day)
    level = replace(
        template,
        trip_id="LEVEL",
        net=Decimal(0),
        gross=Decimal(0),
        entry_ts=template.entry_ts,
        exit_ts=template.entry_ts.replace(minute=(template.entry_ts.minute + 1) % 60)
        if template.exit_ts.date() == template.entry_ts.date()
        else template.exit_ts,
    )
    before, after = _figures(trips), _figures(trips + [level])
    strike0, even0, days0, held0, fall0, drop0 = before
    strike1, even1, days1, held1, fall1, drop1 = after
    assert (strike1.wins, strike1.losses, strike1.rate_percent) == (
        strike0.wins,
        strike0.losses,
        strike0.rate_percent,
    )
    assert even1 == even0
    assert fall1[0] == fall0[0] and drop1 == drop0
    assert [d.net for d in days1] == [d.net for d in days0]
    assert sum(d.trips for d in days1) == sum(d.trips for d in days0) + 1
    assert held1 == held0 + (0 if level.closed_same_day else 1)
    assert strike1.scratches == strike0.scratches + 1


@RUN
@given(gen.fills(), st.randoms(use_true_random=False), st.integers(0, 100))
def test_fills_in_any_order_or_split_in_two_uploads_pair_into_the_same_trips(
    fills, rng: random.Random, cut: int
):
    from services.production.ctr.reconstruct import reconstruct

    def read(batch):
        r = reconstruct(batch)
        return (
            [(t.contract_key, t.entry_ts, t.exit_ts, t.quantity, t.gross_pnl) for t in r.round_trips],
            [(o.contract_key, o.quantity) for o in r.open_positions],
        )

    whole = read(fills)
    mixed = list(fills)
    rng.shuffle(mixed)
    assert read(mixed) == whole
    at = cut * len(mixed) // 100
    assert read(mixed[at:] + mixed[:at]) == whole
