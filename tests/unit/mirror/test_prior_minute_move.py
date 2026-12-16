"""TICKET-899: the one public reading of a trip's prior minute, in points, with its sign.

``prior_minute.prior_minute_move(entry, series, closed=None)`` gives the market's move in the last
full minute before the entry minute, close to close (close of the bar two minutes before the entry
minute to the close of the bar one minute before it, both on the entry's day), with the contract
month check inside it. The prior-minute page reads its sign through the same helper, so no second
copy of the rule exists. A missing bar, or a month the series doesn't follow, comes back as a named
Reason and never as a number.

Every price below is made up and worked by hand. The entry is Wednesday 7 Jan 2026, 10:05:30 IST,
so the entry minute m0 is 10:05, the bar one before it is 10:04 and the bar two before it is 10:03.

    10:03 close 100.00   10:04 close 101.50   ->  +1.50 points, sign +1   (up)
    10:03 close 100.00   10:04 close  98.25   ->  -1.75 points, sign -1   (down)
    10:03 close 100.00   10:04 close 100.00   ->   0.00 points, sign  0   (a flat minute)

``your_way`` multiplies the market's sign by the trade's direction: a long (+1) buying into the
up minute is +1, a short (-1) selling into it is -1, a flat minute is 0 for either.

The month rule (crude only, whose series is MCX's near month): the near month on 7 Jan 2026 is
January, because the January future expires on the 19th and that is still ahead. On 20 Jan 2026
it is February. A trip whose contract month is not the near month is left out with a Reason.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from services.production.mirror import prior_minute as pm
from tests.helpers.bar_table import BarTable

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 1, 7)
NOTHING_CLOSED: frozenset[date] = frozenset()


def fn():
    """The new function, as an assertion: a RED test fails here, not on an import."""
    got = getattr(pm, "prior_minute_move", None)
    assert got is not None, "prior_minute.prior_minute_move does not exist yet"
    return got


def at(hh: int, mm: int, day: date = DAY) -> datetime:
    return datetime(
        day.year, day.month, day.day, hh, mm, tzinfo=pm.IST
    )  # a bar is labelled by its IST minute


def bars(closes: dict[tuple[int, int], float], day: date = DAY) -> BarTable:
    return BarTable(
        {at(h, m, day): pm.Bar(open=c, close=c) for (h, m), c in closes.items()}, day, day
    )


def entry(
    direction: int | None = 1,
    underlying: str = "NIFTY",
    months=None,
    day: date = DAY,
    hh: int = 10,
    mm: int = 5,
    ss: int = 30,
) -> pm.Entry:
    ts = datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=IST)
    return pm.Entry("t1", underlying, ts, direction, contract_months=months)


UP = {(10, 3): 100.0, (10, 4): 101.5}
DOWN = {(10, 3): 100.0, (10, 4): 98.25}
FLAT = {(10, 3): 100.0, (10, 4): 100.0}


def test_an_up_minute_is_plus_points_with_sign_plus_one():
    got = fn()(entry(), {"NIFTY": bars(UP)})
    assert got.points == 1.5 and got.sign == 1


def test_a_down_minute_is_minus_points_with_sign_minus_one():
    got = fn()(entry(), {"NIFTY": bars(DOWN)})
    assert got.points == -1.75 and got.sign == -1


def test_a_flat_minute_is_zero_points_and_sign_zero_not_a_missing_bar():
    got = fn()(entry(), {"NIFTY": bars(FLAT)})
    assert got.points == 0.0 and got.sign == 0
    assert not isinstance(got, pm.Reason)


def test_your_way_is_the_markets_sign_times_the_trades_direction():
    up, down, flat = ({"NIFTY": bars(b)} for b in (UP, DOWN, FLAT))
    assert fn()(entry(direction=1), up).your_way == 1  # long, market up
    assert fn()(entry(direction=-1), up).your_way == -1  # short, market up
    assert fn()(entry(direction=1), down).your_way == -1  # long, market down
    assert fn()(entry(direction=-1), down).your_way == 1  # short, market down
    assert fn()(entry(direction=1), flat).your_way == 0
    assert fn()(entry(direction=-1), flat).your_way == 0


def test_the_points_do_not_depend_on_the_direction():
    series = {"NIFTY": bars(UP)}
    assert (
        fn()(entry(direction=1), series).points == fn()(entry(direction=-1), series).points == 1.5
    )


def test_a_missing_bar_one_before_is_a_named_reason_not_a_number():
    got = fn()(entry(), {"NIFTY": bars({(10, 3): 100.0})})
    assert got is pm.Reason.NO_PRIOR_BAR


def test_a_missing_bar_two_before_is_its_own_named_reason():
    got = fn()(entry(), {"NIFTY": bars({(10, 4): 101.5})})
    assert got is pm.Reason.NO_BAR_TWO_BEFORE


def test_a_bar_from_the_night_before_is_never_borrowed():
    """An entry at 09:00:30 has no bar one or two minutes before it on its own day (the day opens
    at 09:00), and the previous evening's bars are never used to fill the gap."""
    series = {"NIFTY": BarTable({at(9, 0): pm.Bar(1.0, 1.0)}, DAY, DAY)}
    assert fn()(entry(hh=9, mm=0, ss=30), series) is pm.Reason.NO_PRIOR_BAR


def test_no_series_no_cover_and_no_direction_are_named_reasons():
    assert fn()(entry(), {}) is pm.Reason.NO_SERIES
    assert fn()(entry(underlying=None), {"NIFTY": bars(UP)}) is pm.Reason.NO_SERIES
    other_day = BarTable({}, date(2026, 1, 8), date(2026, 1, 9))
    assert fn()(entry(), {"NIFTY": other_day}) is pm.Reason.NOT_COVERED
    assert fn()(entry(direction=None), {"NIFTY": bars(UP)}) is pm.Reason.NO_DIRECTION


def test_a_naive_entry_time_is_refused_not_given_the_machines_zone():
    naive = pm.Entry("t1", "NIFTY", datetime(2026, 1, 7, 10, 5, 30), 1)  # noqa: DTZ001 - the case under test
    with pytest.raises(ValueError, match="time zone"):
        fn()(naive, {"NIFTY": bars(UP)})


# ---------- the month check, inside the function ----------

JAN, FEB = frozenset({(2026, 1)}), frozenset({(2026, 2)})


def test_crude_in_the_near_month_is_measured():
    got = fn()(
        entry(underlying="CRUDEOIL", months=JAN), {"CRUDEOIL": bars(UP)}, closed=NOTHING_CLOSED
    )
    assert got.points == 1.5


def test_crude_in_another_month_is_left_out_with_the_month_reason_never_a_number():
    got = fn()(
        entry(underlying="CRUDEOIL", months=FEB), {"CRUDEOIL": bars(UP)}, closed=NOTHING_CLOSED
    )
    assert got is pm.Reason.MONTH


def test_the_near_month_rolls_after_the_19th_so_january_is_then_the_wrong_month():
    """Wednesday 21 Jan 2026: the January future expired on Monday the 19th, so the series is
    February's. The same trip in January contracts is left out; in February it is measured."""
    day = date(2026, 1, 21)
    series = {"CRUDEOIL": bars(UP, day)}

    def e(months):
        return entry(underlying="CRUDEOIL", months=months, day=day)

    assert fn()(e(JAN), series, closed=NOTHING_CLOSED) is pm.Reason.MONTH
    assert fn()(e(FEB), series, closed=NOTHING_CLOSED).points == 1.5


def test_a_contract_with_no_known_month_is_a_named_reason():
    series = {"CRUDEOIL": bars(UP)}
    assert (
        fn()(entry(underlying="CRUDEOIL", months=None), series, closed=NOTHING_CLOSED)
        is pm.Reason.NO_MONTH
    )
    assert (
        fn()(entry(underlying="CRUDEOIL", months=frozenset({None})), series, closed=NOTHING_CLOSED)
        is pm.Reason.NO_MONTH
    )


def test_a_monthly_future_without_a_month_rule_is_a_named_reason():
    got = fn()(entry(underlying="GOLD", months=JAN), {"GOLD": bars(UP)}, closed=NOTHING_CLOSED)
    assert got is pm.Reason.NO_MONTH_RULE


def test_an_underlying_with_no_contract_months_is_not_asked_for_one():
    assert fn()(entry(underlying="NIFTY", months=None), {"NIFTY": bars(UP)}).points == 1.5


# ---------- one place: the page's sign and this function agree ----------


@pytest.mark.parametrize("closes", [UP, DOWN, FLAT, {(10, 3): 100.0}, {(10, 4): 101.5}])
def test_the_count_reads_the_same_sign_or_reason_this_function_gives(closes):
    series = {"NIFTY": bars(closes)}
    move = fn()(entry(), series)
    read = pm.read_trip(entry(), series)
    assert read.before == (move.sign if not isinstance(move, pm.Reason) else move)


# ---------- the stored reading holds the move in points (TICKET-899) ----------


def read(closes, **kw):
    return pm.read_trip(entry(**kw), {"NIFTY": bars(closes)})


def points_of(r):
    """``TripRead.points`` as an assertion: a RED test fails here, not on an attribute error."""
    assert hasattr(r, "points"), "TripRead.points does not exist yet"
    return r.points


@pytest.mark.parametrize(
    ("closes", "stored_p"),
    [
        (UP, "1.50"),  # 101.5 - 100.0
        (DOWN, "-1.75"),  # 98.25 - 100.0
        (FLAT, "0.00"),  # 100.0 - 100.0
        (
            {(10, 3): 100.0, (10, 4): 99.999},
            "0.00",
        ),  # -0.001 is -0.00 to two places: never written so
        ({(10, 3): 100.0, (10, 4): 100.125}, "0.13"),  # 0.125 rounds half up, not to the even 0.12
        ({(10, 3): 100.0, (10, 4): 99.875}, "-0.13"),  # -0.125 rounds half up, away from zero
    ],
)
def test_the_stored_p_is_the_move_in_points_to_two_decimals_with_its_sign(closes, stored_p):
    """TICKET-899: "p" is a string, exactly two decimals and its sign, rounded half up."""
    got = pm.stored_of(read(closes))
    assert got.get("p") == stored_p
    assert got["v"] == 1


def test_float_noise_in_the_difference_still_stores_6_50():
    """TICKET-899: closes 106.4999999 and 100.0 differ by 6.4999999 in floats; to two places that
    is 6.50, written as the string "6.50"."""
    got = pm.stored_of(read({(10, 3): 100.0, (10, 4): 106.4999999}))
    assert got.get("p") == "6.50"


def test_a_numpy_float_difference_stores_p_too():
    """TICKET-899: the bar table hands back numpy floats, whose repr is not a plain number; the
    stored "p" is still the two-decimal string."""
    import numpy as np

    assert format(pm.points_to_decimal(np.float64(106.5) - np.float64(100.0)), "f") == "6.50"
    assert format(pm.points_to_decimal(np.float64(-3.0)), "f") == "-3.00"


@pytest.mark.parametrize("closes", [UP, DOWN, FLAT])
def test_the_reads_points_are_the_functions_points_to_two_decimals(closes):
    """TICKET-899: the stored value is the one ``prior_minute_move`` gives, read once."""
    from decimal import Decimal

    series = {"NIFTY": bars(closes)}
    moved = fn()(entry(), series)
    got = points_of(pm.read_trip(entry(), series))
    assert isinstance(got, Decimal)
    assert got == Decimal(f"{moved.points:.2f}")


@pytest.mark.parametrize("closes", [UP, DOWN, FLAT, {(10, 3): 100.0, (10, 4): 106.4999999}])
def test_a_read_survives_being_stored_and_read_back_with_its_points(closes):
    """TICKET-899: ``read_of_stored(stored_of(r)).points == r.points``."""
    r = read(closes)
    back = pm.read_of_stored(r.trip_id, pm.stored_of(r))
    assert points_of(r) is not None
    assert back.points == r.points
    assert back.before == r.before


def test_no_p_when_a_bar_for_the_prior_minute_is_missing():
    """TICKET-899: no prior bar, and no bar two before, store a reason and no points."""
    for closes, reason in (
        ({(10, 3): 100.0}, pm.Reason.NO_PRIOR_BAR),
        ({(10, 4): 101.5}, pm.Reason.NO_BAR_TWO_BEFORE),
    ):
        r = read(closes)
        assert r.before is reason
        assert points_of(r) is None
        got = pm.stored_of(r)
        assert "p" not in got and got["b"] == reason.value


def test_no_p_when_the_trip_is_left_out():
    """TICKET-899: no series, a day the series doesn't cover and no single direction store no points."""
    other_day = BarTable({}, date(2026, 1, 8), date(2026, 1, 9))
    for r in (
        pm.read_trip(entry(), {}),
        pm.read_trip(entry(), {"NIFTY": other_day}),
        pm.read_trip(entry(direction=None), {"NIFTY": bars(UP)}),
    ):
        assert r.left_out is not None
        assert points_of(r) is None
        assert "p" not in pm.stored_of(r)


def test_a_stored_reading_without_p_reads_back_with_points_none():
    """TICKET-899: an older row, written before the points were stored, still reads."""
    older = {"v": 1, "d": 1, "x": None, "b": 1, "a": {"30": 0}}
    back = pm.read_of_stored("t1", older)
    assert points_of(back) is None
    assert back.before == 1
    assert "p" not in pm.stored_of(pm.read_of_stored("t1", older))


def test_a_stored_p_reads_back_as_a_decimal():
    from decimal import Decimal

    back = pm.read_of_stored(
        "t1", {"v": 1, "d": 1, "x": None, "b": 1, "p": "-3.00", "a": {"30": 0}}
    )
    assert points_of(back) == Decimal("-3.00")
    assert isinstance(back.points, Decimal)
