"""TICKET-1293: his deepest fall from a peak, on "Where the money came from".

The definition is rikk's, signed on the ticket (comment 18545) and written into
docs/product/definitions_v1.md: the running net after charges of his closed trips in exit order;
the peak is the highest running net so far (0 before the first trip); the deepest fall is the
largest peak-minus-running, the earlier on a tie; "from" is the exit day of the trip that set the
peak, "to" the exit day of the bottom trip; trading days below the peak are the days he closed a
trip on, from the day after the peak to the day the running net first came back to it (or to his
last day); "back" is the exit day of that first trip at or above the peak.

The words are typed from the D9 request (comment 18569, signed in 18570).

Every expected value below is worked by hand, one trip a day, each closed the day it opened:

RECOVERED  2 Mar +1,000 (running 1,000, the peak) · 3 Mar -400 (600) · 4 Mar -300 (300, the
           bottom: a fall of 700) · 5 Mar +200 (500) · 6 Mar +600 (1,100: back at 1,000) ·
           9 Mar -100 (1,000: a fall of 100 from the new peak, smaller).
           Fall 700, from 2 Mar to 4 Mar; days below: 3, 4, 5, 6 Mar = 4; back on 6 Mar;
           the trades in it: 3 Mar and 4 Mar.
OPEN       2 Mar +500 (500) · 3 Mar +500 (1,000, the peak) · 4 Mar -800 (200, the bottom: 800) ·
           5 Mar +300 (500). Fall 800, from 3 Mar to 4 Mar; days below: 4, 5 Mar = 2; not back;
           the trade in it: 4 Mar.
FROM_START 2 Mar -300 (-300: a fall of 300 from the start's 0) · 3 Mar +500 (200: back).
           Fall 300, from the start of his file to 2 Mar; days below: 2, 3 Mar = 2; back 3 Mar.
NO_FALL    +100, +200, +300: the running net never falls below a peak.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page

D = Decimal
DAYS = [date(2026, 3, 2) + timedelta(days=n) for n in range(5)] + [date(2026, 3, 9)]


def trip(n: int, net: int) -> mx.Trip:
    opened = datetime.fromisoformat(f"{DAYS[n].isoformat()}T10:00:00+05:30")
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, D(100), D(100), D(net), entry_ts=opened)
    return mx.Trip(
        trip_id=f"t{n}",
        symbol="NIFTY",
        trading_day=DAYS[n].isoformat(),
        entry_ts=opened,
        exit_ts=opened + timedelta(minutes=10),
        holding_seconds=600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


RECOVERED = [trip(0, 1000), trip(1, -400), trip(2, -300), trip(3, 200), trip(4, 600), trip(5, -100)]
OPEN = [trip(0, 500), trip(1, 500), trip(2, -800), trip(3, 300)]
FROM_START = [trip(0, -300), trip(1, 500)]
NO_FALL = [trip(0, 100), trip(1, 200), trip(2, 300)]

# Changed by hand for the desk terms (comment 18608, signed in 18609): the maths is unchanged.
HEADING = "Your max drawdown (peak to trough)"
CAPTION = "Your running net after charges, trade by trade. The shaded stretch is your max drawdown."
LINK = "See the trades in this drawdown"


# ---------- gate 4: the figures, by hand ----------


def test_a_recovered_fall():
    f = mx.fall_from_peak(RECOVERED)
    assert f.amount == D(700)
    assert (f.from_day, f.to_day) == ("2026-03-02", "2026-03-04")
    assert f.days_below == 4
    assert f.back_day == "2026-03-06"
    assert f.trip_ids == ("t1", "t2")


def test_an_open_fall():
    f = mx.fall_from_peak(OPEN)
    assert f.amount == D(800)
    assert (f.from_day, f.to_day) == ("2026-03-03", "2026-03-04")
    assert f.days_below == 2
    assert f.back_day is None
    assert f.trip_ids == ("t2",)


def test_a_fall_from_the_start_of_his_file():
    f = mx.fall_from_peak(FROM_START)
    assert f.amount == D(300)
    assert (f.from_day, f.to_day) == (None, "2026-03-02")
    assert f.days_below == 2
    assert f.back_day == "2026-03-03"
    assert f.trip_ids == ("t0",)


def test_no_fall():
    f = mx.fall_from_peak(NO_FALL)
    assert f.amount == D(0)
    assert f.to_day is None and f.back_day is None and f.trip_ids == ()


def test_one_definition_with_the_biggest_drop_home_already_shows():
    for record in (RECOVERED, OPEN, FROM_START):
        drop, fall = mx.biggest_drop(record), mx.fall_from_peak(record)
        assert (fall.amount, fall.from_day, fall.to_day) == (
            drop.value,
            drop.from_day,
            drop.to_day,
        )


# ---------- gate 2: the page says it ----------


def test_the_money_page_says_a_recovered_fall():
    text = readable(fact_page("money", RECOVERED))
    assert HEADING in text
    assert "₹700, from 02 Mar 2026 to 04 Mar 2026" in text
    assert "Time to recover: 4 trading days" in text
    assert "Back at that peak on 06 Mar 2026" in text
    assert CAPTION in text


def test_the_money_page_says_an_open_fall():
    text = readable(fact_page("money", OPEN))
    assert "₹800, from 03 Mar 2026 to 04 Mar 2026" in text
    assert "2 trading days below that peak so far" in text
    assert "Not back at that peak yet" in text


def test_a_fall_from_the_start_is_said_so():
    text = readable(fact_page("money", FROM_START))
    assert "₹300, from the start of your file to 02 Mar 2026" in text


def test_no_fall_is_said_plainly():
    text = readable(fact_page("money", NO_FALL))
    assert "No drawdown from a peak in this period" in text
    assert "Back at that peak" not in text and "Not back at that peak" not in text


def test_the_chart_draws_the_line_and_shades_the_fall():
    html = fact_page("money", RECOVERED)
    part = html.split('class="peak-fall"')[1]
    assert "<polyline" in part and "peak-fall__band" in part


# ---------- gate 3: the fall opens its trades ----------


def test_the_shaded_stretch_and_its_row_open_the_trades_in_the_fall():
    html = fact_page("money", RECOVERED)
    part = html.split('class="peak-fall"')[1]
    assert part.count("/mirror/fact/risk/trades?fall=deepest") >= 2  # the band and the row
    assert LINK in readable(part)
    assert 'data-chart-caption="band">Tap the shaded stretch to see its trades</p>' in part


def test_the_list_holds_exactly_the_trades_in_the_fall():
    got = TL.listing("risk", SF.record_context(RECOVERED), {"fall": "deepest"}, {})
    assert got["shown"] == 2 and got["total"] == len(RECOVERED)
    labels = [c["label"] for f in got["filters"] if f["name"] == "fall" for c in f["choices"]]
    assert labels == ["In your max drawdown"]


# ---------- gate 5: no cause, no judgement ----------


def test_no_word_names_a_cause_or_a_judgement():
    text = readable(fact_page("money", OPEN).split('class="peak-fall"')[1]).lower()
    for word in ("because", "should", "mistake", "bad", "good", "poor", "too much", "revenge"):
        assert word not in text, word


# Review of 19 Dec: a fall with paise printed −₹27,647 here while Home's "Biggest drop" card printed
# the same fall as −₹27,646 (its high and low cut first, the drop their difference). One fall, one
# amount. Rupee figures are cut toward zero: peak 444.60 then a trade of −27,647 leaves a low of
# −27,202.40, so Home prints a high of 444 and a low of −27,202, and the drop between them 27,646;
# the fall's own 27,647 cut alone would print a rupee more.
PAISE = [trip(0, D("444.60")), trip(1, D("-27647"))]


def test_the_fall_prints_the_amount_home_prints_for_the_same_drop():
    text = readable(fact_page("money", PAISE))
    assert "₹27,646, from 02 Mar 2026 to 03 Mar 2026" in text
    table = text[text.index("Your max drawdown, as numbers") :]
    assert "27,646" in table and "27,647" not in table.split("Before charges")[0]


def test_the_table_prints_the_fall_as_a_loss_not_a_gain():
    # The Fall column printed "+₹700": a fall is money given back, printed as Home prints it.
    text = readable(fact_page("money", RECOVERED))
    table = text[text.index("Your max drawdown, as numbers") :]
    assert "−₹700" in table and "+₹700" not in table
