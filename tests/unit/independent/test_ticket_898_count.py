"""TICKET-898: an independent count of the prior-minute figure, from spec s4.7 and the rulings.

Every expected number below was worked out by hand on BARS, never copied from program output.
Bars are stamped at the START of their minute (s4.7.2). Entry t lies in minute m0.

Rulings on TICKET-898 (13 Nov 2026) that this file pins:
  D1  "+N after entry" runs from the close of the entry-minute bar (bar m0) to the close of
      bar m0 + N. Anything earlier counts seconds that came before the entry.
  D2  (ruled b) the minute before entry is read close to close: close(m0 - 2) to close(m0 - 1),
      both bars on the entry's day. Bar m0 - 1's own open to close stays only as a sensitivity.
  D3  a count drops a trip only when a bar that count needs is missing, and the reason names
      the bar: the prior count needs bars m0 - 1 and m0 - 2 (on the entry's day); a +N count
      needs bar m0 and bar m0 + N.

Founder's confirmations on TICKET-898 (5 Dec 2026) that this file pins:
  (a) a multi-leg position takes one direction, by s4.7.8, and is counted once, as one position.
  (b) a whole day missing inside the series' range carries the per-bar reason, as 891 does.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from scripts.independent_count_898 import (
    LONG,
    SHORT,
    Series,
    Trip,
    count,
    direction,
    load_series,
    load_trips,
)

D = "2026-01-05"
EXPIRY = "2026-01-27"


def _t(hms: str, day: str = D) -> datetime:
    return datetime.fromisoformat(f"{day} {hms}")


# stamp (start of minute): (open, close). No bar at 08:59 (before the open) or 09:07 (a gap).
BARS = {
    "09:00": (100.0, 100.0),
    "09:01": (100.5, 101.0),
    "09:02": (104.0, 103.0),
    "09:03": (103.0, 103.0),
    "09:04": (103.0, 102.0),
    "09:05": (102.0, 104.0),
    "09:06": (104.0, 105.0),
    "09:08": (105.5, 106.0),
}


def _series() -> Series:
    return Series({_t(k + ":00"): v for k, v in BARS.items()})


# Prior = close(m0 - 2) to close(m0 - 1). The comment on each trip is its prior reading.
TRIPS = [
    Trip("A", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:03:20")),  # close 101 to 103 is +2, long: with
    Trip("B", "MCX_CRUDEOIL", "FUT", "SELL", _t("09:03:00")),  # +2, short: against
    Trip(
        "C", "MCX_CRUDEOILM", "PUT", "BUY", _t("09:05:10")
    ),  # close 103 to 102 is -1, put=short: with
    Trip("D", "MCX_CRUDEOIL", "PUT", "SELL", _t("09:04:59")),  # close 103 to 103 is 0: flat
    # E is one position of two legs, a call against a put: s4.7.8 gives it no single direction.
    Trip("E1", "MCX_CRUDEOIL", "CALL", "BUY", _t("09:03:20"), "E", 100.0, 1, EXPIRY),
    Trip("E2", "MCX_CRUDEOIL", "PUT", "BUY", _t("09:03:20"), "E", 100.0, 1, EXPIRY),
    Trip("F", "MCX_NATURALGAS", "FUT", "BUY", _t("09:03:20")),  # no series
    Trip("G", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:03:20", "2026-02-10")),  # not covered
    Trip("H", "MCX_CRUDEOIL", "CALL", "BUY", _t("09:00:30")),  # prior bar 08:59 missing
    Trip("I", "MCX_CRUDEOIL", "CALL", "BUY", _t("09:07:30")),  # close 104 to 105 is +1, long: with
    Trip("J", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:08:10")),  # prior bar 09:07 missing
    Trip("K", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:06:30")),  # close 102 to 104 is +2, long: with
]


@pytest.fixture
def result():
    return count(TRIPS, {"CRUDE": _series()}, horizons=(2,))


def test_direction_table_s4_7_7():
    assert direction("CALL", "BUY") == LONG
    assert direction("PUT", "BUY") == SHORT
    assert direction("CALL", "SELL") == SHORT
    assert direction("PUT", "SELL") == LONG
    assert direction("FUT", "BUY") == LONG
    assert direction("FUT", "SELL") == SHORT
    assert direction("STOCK", "BUY") == LONG
    # There is no "MULTI" kind any more: a multi-leg position is read from its legs (s4.7.8).
    with pytest.raises(ValueError):
        direction("MULTI", "BUY")


def test_prior_minute_headline(result):
    # with: A, C, I, K. against: B. flat: D.
    p = result.prior
    assert (p.with_, p.against, p.flat, p.measured) == (4, 1, 1, 6)


def test_prior_minute_unmeasured_each_with_its_reason(result):
    assert dict(result.prior.unmeasured) == {
        "no_single_direction": 1,
        "no_series_for_underlying": 1,
        "series_does_not_cover": 1,
        "missing_prior_bar": 2,
    }
    assert result.prior.measured + sum(result.prior.unmeasured.values()) == result.total == 11


def test_prior_minute_is_close_to_close(result):
    # A enters 09:03:20, so its prior bar is 09:02, which closed at 103; the bar before it closed
    # at 101. That is +2 and A is long: with. The bar's own open to close (104 to 103 = -1) would
    # read it as against.
    assert result.prior.per_trip["A"] == "with"


def test_entry_on_the_minute_reads_the_bar_before_not_the_entry_bar(result):
    # B enters at 09:03:00 exactly. Shifting a minute (the entry bar against the one before it)
    # would give close 103 to close 103 = flat, not "against".
    assert result.prior.per_trip["B"] == "against"


def test_bought_put_is_short_the_underlying(result):
    assert result.prior.per_trip["C"] == "with"


def test_a_gap_is_never_filled_with_the_nearest_bar(result):
    # J's prior bar 09:07 is missing. C's +2 bar is 09:07, also missing.
    assert result.prior.per_trip["J"] == "missing_prior_bar"
    assert result.after[2].per_trip["C"] == "missing_horizon_bar"


def test_plus_two_runs_from_the_close_of_the_entry_minute(result):
    # close of bar m0 + 2 less close of bar m0:
    # A 09:05 104 - 09:03 103 = +1 long: with. B same move, short: against.
    # D 09:06 105 - 09:04 102 = +3 sold put (long): with. H 09:02 103 - 09:00 100 = +3: with.
    # K 09:08 106 - 09:06 105 = +1 long: with.
    # C no bar 09:07. I no entry bar 09:07. J no bar 09:10.
    a = result.after[2]
    assert (a.with_, a.against, a.flat, a.measured) == (4, 1, 0, 5)
    assert dict(a.unmeasured) == {
        "no_single_direction": 1,
        "no_series_for_underlying": 1,
        "series_does_not_cover": 1,
        "missing_entry_minute_bar": 1,
        "missing_horizon_bar": 2,
    }
    # A tells the bases apart: from the start of the entry minute it would read
    # close(09:04) 102 - close(09:02) 103 = -1, against.
    assert a.per_trip["A"] == "with"


def test_each_count_needs_only_the_bars_it_uses(result):
    # H: prior bar 08:59 missing, yet +2 needs only bars 09:00 and 09:02, so it is measured.
    assert result.prior.per_trip["H"] == "missing_prior_bar"
    assert result.after[2].per_trip["H"] == "with"
    # I: entry bar 09:07 missing (the entry-minute bar is reported first), yet its prior bar
    # 09:06 is there, so the prior count still measures it.
    assert result.prior.per_trip["I"] == "with"
    assert result.after[2].per_trip["I"] == "missing_entry_minute_bar"


def test_open_to_close_is_reported_separately_as_a_sensitivity(result):
    # The bar's own open to its own close, never the headline: A's bar 09:02 is 104 to 103 = -1,
    # long: against, where the ruled reading says with.
    alt = result.prior_open_close
    assert alt.per_trip["A"] == "against"
    assert result.prior.per_trip["A"] == "with"
    assert (alt.with_, alt.against, alt.flat, alt.measured) == (4, 1, 1, 6)
    assert dict(alt.unmeasured)["missing_prior_bar"] == 2


def test_default_horizons_are_the_tickets():
    assert sorted(count([], {"CRUDE": _series()}).after) == [5, 15, 30, 60]


def test_loader_refuses_a_stamp_off_the_minute(tmp_path):
    p = tmp_path / "bars.csv"
    p.write_text(
        "datetime,open,high,low,close,volume\n2026-01-05 09:00:30,1,1,1,1,0\n", encoding="utf-8"
    )
    with pytest.raises(ValueError):
        load_series(p)


def test_loader_reads_start_stamped_closes(tmp_path):
    p = tmp_path / "bars.csv"
    p.write_text(
        "datetime,open,high,low,close,volume\n"
        "2026-01-05 09:00:00,100,101,99,100.5,10\n"
        "2026-01-05 09:01:00,100.5,102,100,101.5,10\n",
        encoding="utf-8",
    )
    assert load_series(p).price_at_edge(_t("09:02:00")) == 101.5


def test_an_entry_in_a_minute_with_no_bar_counts_before_and_leaves_every_after_count():
    # D5. I enters at 09:07:30 and there is no 09:07 bar (a gap, or a late stamp). The code does
    # not know why, so the reason says only that the bar is missing, never "outside the session".
    # Prior reads the close of 09:05 (104) to the close of 09:06 (105): +1, long, with. Every +N
    # starts from the close of the 09:07 bar, so none can be measured.
    trip = Trip("I", "MCX_CRUDEOIL", "CALL", "BUY", _t("09:07:30"))
    r = count([trip], {"CRUDE": _series()}, horizons=(5, 15, 30, 60))
    assert r.prior.per_trip["I"] == "with"
    assert (r.prior.with_, r.prior.measured) == (1, 1)
    for h in (5, 15, 30, 60):
        assert r.after[h].per_trip["I"] == "missing_entry_minute_bar"
        assert r.after[h].measured == 0
        assert dict(r.after[h].unmeasured) == {"missing_entry_minute_bar": 1}


def test_a_missing_bar_two_before_drops_only_the_prior_count_and_names_that_bar():
    # L enters 09:01:30: bar 09:00 is there, bar 08:59 is not. M enters 09:09:20: bar 09:08 is
    # there, bar 09:07 is the gap. Neither can be read close to close.
    trips = [
        Trip("L", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:01:30")),
        Trip("M", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:09:20")),
    ]
    r = count(trips, {"CRUDE": _series()}, horizons=(2,))
    assert r.prior.per_trip == {"L": "missing_bar_two_before", "M": "missing_bar_two_before"}
    # +2 needs bar m0 and bar m0 + 2, not the prior bars: L has both (close 101 to close 103 is
    # +2, long: with).
    assert r.after[2].per_trip["L"] == "with"
    # The bar's own open to close needs only bar m0 - 1: L's 09:00 is 100 to 100 (flat), M's
    # 09:08 is 105.5 to 106 (+0.5, long: with).
    assert r.prior_open_close.per_trip == {"L": "flat", "M": "with"}


def test_both_bars_must_be_on_the_entry_day_so_nothing_is_borrowed_from_the_night_before():
    bars = {
        _t("23:58:00", "2026-01-05"): (99.0, 100.0),
        _t("23:59:00", "2026-01-05"): (100.0, 101.0),
        _t("00:00:00", "2026-01-06"): (101.0, 102.0),
        _t("00:01:00", "2026-01-06"): (102.0, 103.0),
    }
    entries = (("X", "00:00:30"), ("Y", "00:01:30"), ("Z", "00:02:30"))
    trips = [Trip(k, "MCX_CRUDEOIL", "FUT", "BUY", _t(hms, "2026-01-06")) for k, hms in entries]
    r = count(trips, {"CRUDE": Series(bars)}, horizons=(2,))
    # X: the minute before is 23:59 of the day before. Y: 00:00 is there, 23:59 is the day before.
    # Z: 00:01 (close 103) against 00:00 (close 102), both on the day: +1, long, with.
    assert r.prior.per_trip == {
        "X": "missing_prior_bar",
        "Y": "missing_bar_two_before",
        "Z": "with",
    }


def _leg(tid, kind, side, strike, units=1, hms="09:03:20", expiry=EXPIRY, position="P"):
    return Trip(tid, "MCX_CRUDEOIL", kind, side, _t(hms), position, strike, units, expiry)


def test_a_multi_leg_position_is_counted_once_entering_with_its_first_leg():
    # (a): one direction per position, one row per position. Bought 100 call at 09:03:20, sold
    # 110 call at 09:05:10: a debit call vertical, long (s4.7.8). It enters with its first leg,
    # in minute 09:03, so the prior minute is close 101 to close 103 = +2, long: with. Read from
    # the second leg's minute it would be close 103 to close 102 = -1: against.
    legs = [_leg("P1", "CALL", "BUY", 100.0), _leg("P2", "CALL", "SELL", 110.0, hms="09:05:10")]
    r = count(legs, {"CRUDE": _series()}, horizons=(2,))
    assert r.total == 1
    assert r.prior.per_trip == {"P": "with"}
    # +2 from the close of 09:03 (103) to the close of 09:05 (104) = +1, long: with. From the
    # second leg's minute it would need bar 09:07, which is missing.
    assert r.after[2].per_trip == {"P": "with"}


# s4.7.8, each shape read by hand from the section's words. Every position enters at 09:03:20,
# where the prior minute rose (+2), so a long position reads "with", a short one "against".
SHAPES = [
    (
        "a debit call vertical is long",
        [("CALL", "BUY", 100.0, 1), ("CALL", "SELL", 110.0, 1)],
        "with",
    ),
    (
        "a credit call vertical short",
        [("CALL", "SELL", 100.0, 1), ("CALL", "BUY", 110.0, 1)],
        "against",
    ),
    (
        "a debit put vertical is short",
        [("PUT", "BUY", 110.0, 1), ("PUT", "SELL", 100.0, 1)],
        "against",
    ),
    ("a credit put vertical long", [("PUT", "SELL", 110.0, 1), ("PUT", "BUY", 100.0, 1)], "with"),
    (
        "the larger-delta leg carries more units than the other: that leg's direction",
        [("CALL", "BUY", 100.0, 2), ("CALL", "SELL", 110.0, 1)],
        "with",
    ),
    (
        "fewer units on the larger-delta leg: no single direction",
        [("CALL", "BUY", 100.0, 1), ("CALL", "SELL", 110.0, 2)],
        "no_single_direction",
    ),
    (
        "a call against a put: no single direction",
        [("CALL", "BUY", 100.0, 1), ("PUT", "SELL", 100.0, 1)],
        "no_single_direction",
    ),
    (
        "a butterfly, three strikes: no single direction",
        [("CALL", "BUY", 100.0, 1), ("CALL", "SELL", 110.0, 2), ("CALL", "BUY", 120.0, 1)],
        "no_single_direction",
    ),
    (
        "after netting the units at each strike: two units bought and one sold at 100 is one bought",
        [("CALL", "BUY", 100.0, 2), ("CALL", "SELL", 100.0, 1), ("CALL", "SELL", 110.0, 1)],
        "with",
    ),
]


@pytest.mark.parametrize("why, legs, expected", SHAPES, ids=[s[0] for s in SHAPES])
def test_s4_7_8_gives_a_position_one_direction_from_its_legs(why, legs, expected):
    trips = [_leg(f"L{i}", k, s, strike, units) for i, (k, s, strike, units) in enumerate(legs)]
    r = count(trips, {"CRUDE": _series()}, horizons=(2,))
    assert r.prior.per_trip == {"P": expected}, why


def test_two_expiries_are_not_one_shape_so_no_single_direction():
    legs = [
        _leg("P1", "CALL", "BUY", 100.0),
        _leg("P2", "CALL", "SELL", 110.0, expiry="2026-02-24"),
    ]
    r = count(legs, {"CRUDE": _series()}, horizons=(2,))
    assert r.prior.per_trip == {"P": "no_single_direction"}


def test_a_whole_day_missing_inside_the_range_is_a_missing_bar_not_a_date_outside_it():
    # (b): one mechanism for absent data. The series runs 5 to 7 Jan with no bar at all on 6 Jan.
    # Q (6 Jan) is inside the range, so its bars are missing; R (8 Jan) is after the last day.
    bars = {_t(k + ":00", day): v for day in ("2026-01-05", "2026-01-07") for k, v in BARS.items()}
    trips = [
        Trip("Q", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:03:20", "2026-01-06")),
        Trip("R", "MCX_CRUDEOIL", "FUT", "BUY", _t("09:03:20", "2026-01-08")),
    ]
    r = count(trips, {"CRUDE": Series(bars)}, horizons=(2,))
    assert r.prior.per_trip == {"Q": "missing_prior_bar", "R": "series_does_not_cover"}
    assert r.after[2].per_trip == {"Q": "missing_entry_minute_bar", "R": "series_does_not_cover"}


def test_loader_reads_the_legs_of_a_position(tmp_path):
    p = tmp_path / "trips.csv"
    p.write_text(
        "trip_id,profile,kind,side,entry,position,strike,units,expiry\n"
        "P1,MCX_CRUDEOIL,CALL,BUY,2026-01-05 09:03:20,P,100,1,2026-01-27\n"
        "P2,MCX_CRUDEOIL,CALL,SELL,2026-01-05 09:03:50,P,110,1,2026-01-27\n"
        "A,MCX_CRUDEOIL,FUT,BUY,2026-01-05 09:03:20,,,,\n",
        encoding="utf-8",
    )
    r = count(load_trips(p), {"CRUDE": _series()}, horizons=(2,))
    # P: a debit call vertical, long, prior +2: with. A: a bought future, the same minute: with.
    assert r.prior.per_trip == {"P": "with", "A": "with"}
