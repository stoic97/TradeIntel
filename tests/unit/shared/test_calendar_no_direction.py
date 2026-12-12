"""A position on two expiries has no single direction (spec 4.7.8) [TICKET-1182].

The source is the research spec, docs/trade_dna_research_spec_v1_0.md section 4.7.8, not the
code: its one row that gives a multi-leg position a direction requires "Two strikes, one option
type, one expiry, one leg bought and one sold"; every other shape falls to "Any other shape: no
single direction". A calendar (one strike, two expiries) and a diagonal (two strikes, two
expiries) both miss the "one expiry" condition. The diagonal is the case that tests that
condition on its own: on one expiry the same legs are a debit call vertical, long by the same
row (ruled on 902). A calendar would be none by the strike rule alone, because its two legs
net to nothing at their one strike.

Spec 4.7.8, "The exclusion is reported, never silent": a count reading 4.7.7 counts such a
position out with that reason. Two counts read it: the bar figures (from the stored legs) and
the prior-minute count of 898 (from the direction its caller supplies).

What the product builds: ``positions._components`` links option legs only within one
(exchange, symbol, expiry), so trips on two expiries never become one position. They stay two
single-leg positions, each answered by the 4.7.7 table, and since v1.0.6 spec 4.7.8 says so:
"A position whose legs have different expiries is read as one trade per leg, each with its own
direction; it is never one position with no single direction." (rikk, as founder, 18026:
ruling a). That does not contradict the hand-built cases above: they pin what the convention
and the code answer if such a position were ever held as one, which the product never builds.
The split test pins that it is never built, so a change to the linking that starts building
calendars shows up here, and the last test pins the sentence in 4.7.8.

Every leg is made up.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from services.production.market import bar_figures as BF
from services.production.mirror import prior_minute as pm
from services.shared import option_direction as od
from services.shared import positions as pos
from tests.helpers.positions import LONG, SHORT, leg

U = od.Underlying
NEAR = date(2026, 3, 30)
FAR = date(2026, 4, 28)


def calendar():
    """One call strike, bought on the far expiry and sold on the near one, equal units."""
    return [leg(LONG, 23000, 30, expiry=FAR), leg(SHORT, 23000, 20, expiry=NEAR, seconds=2)]


def diagonal(near=NEAR):
    """Lower call bought on the far expiry, higher call sold on the near one, equal units.
    With ``near=FAR`` it is a debit call vertical on one expiry."""
    return [leg(LONG, 23000, 30, expiry=FAR), leg(SHORT, 23100, 10, expiry=near, seconds=2)]


def held_as_one(legs) -> pos.Position:
    """The legs as one position, built by hand: ``group_positions`` never joins two expiries."""
    return pos.Position("p1", tuple(legs), None, pos.RiskUnitSource.UNKNOWN)


# ---------- gate 1 and 2: underlying_direction ----------


def test_a_calendar_has_no_single_direction():
    legs = calendar()
    assert {t.expiry for t in legs} == {NEAR, FAR} and {t.strike for t in legs} == {Decimal(23000)}
    assert od.underlying_direction(held_as_one(legs)) is U.NONE
    assert od.of_legs(legs) is U.NONE


def test_a_diagonal_has_no_single_direction():
    legs = diagonal()
    assert {t.expiry for t in legs} == {NEAR, FAR} and len({t.strike for t in legs}) == 2
    assert od.underlying_direction(held_as_one(legs)) is U.NONE
    assert od.of_legs(legs) is U.NONE


def test_the_same_legs_on_one_expiry_are_long():
    """So the diagonal's none comes from "one expiry" alone: on one expiry it meets the row."""
    assert od.underlying_direction(held_as_one(diagonal(near=FAR))) is U.LONG


# ---------- gate 3: a count reading 4.7.7 reports it, never silently ----------


def _stored(legs) -> BF.Position:
    return BF.Position(
        trip_id="p1",
        legs=tuple(
            BF.Leg(
                exchange=t.exchange,
                symbol=t.symbol,
                segment=t.segment.value,
                direction=t.direction.value,
                option_type=t.option_type.value,
                strike=t.strike,
                quantity=t.quantity,
                expiry=t.expiry,
                entry_ts=t.entry_ts,
                exit_ts=t.exit_ts,
            )
            for t in legs
        ),
    )


class _Prices:
    """Only the underlying is asked for before a position with no direction is counted out."""

    def underlying_of(self, exchange, symbol):
        return "NIFTY"


def test_the_bar_figures_count_it_out_with_its_reason():
    for legs in (calendar(), diagonal()):
        stored = _stored(legs)
        assert BF.direction(stored) == 0
        got = BF.measure(stored, _Prices())
        assert got.trip_id == "p1" and got.reason == BF.NO_DIRECTION
        assert BF.NO_DIRECTION.startswith("no single direction")
        assert got.way is None and got.path == ()


class _Covered:
    """A series that covers every day and has no bars: the direction is checked first."""

    def covers(self, day):
        return True

    def bar(self, minute):
        return None


def test_the_prior_minute_count_reports_it_as_left_out():
    sign = {U.LONG: 1, U.SHORT: -1}
    entries = [
        pm.Entry(
            name, "NIFTY", legs[0].entry_ts, sign.get(od.underlying_direction(held_as_one(legs)))
        )
        for name, legs in (("calendar", calendar()), ("diagonal", diagonal()))
    ]
    result = pm.count(entries, {"NIFTY": _Covered()})
    assert result.total == 2
    assert [(u.trip_id, u.reason.value) for u in result.unmeasured] == [
        ("calendar", "no single direction"),
        ("diagonal", "no single direction"),
    ]
    assert result.before.measured == 0 and result.unmeasured_before == ()


# ---------- what the product builds from such trips today ----------


def test_trips_on_two_expiries_stay_two_single_leg_positions():
    for legs in (calendar(), diagonal()):
        built = pos.group_positions(legs)
        assert [len(p.legs) for p in built] == [1, 1]
        assert sorted(od.underlying_direction(p).value for p in built) == ["long", "short"]


# ---------- the spec says what the product builds (rikk, as founder, 18026: ruling a) ----------

TWO_EXPIRIES = (
    "A position whose legs have different expiries is read as one trade per leg, "
    "each with its own direction; it is never one position with no single direction."
)


def test_spec_4_7_8_says_legs_on_two_expiries_are_one_trade_each():
    """The sentence sits in 4.7.8 itself, beside the test above that pins the split."""
    spec = Path("docs/trade_dna_research_spec_v1_0.md").read_text(encoding="utf-8")
    section = spec.split("**4.7.8 ·", 1)[1].split("**4.7.9 ·", 1)[0]
    assert TWO_EXPIRIES in section
