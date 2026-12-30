"""Scope's first page: three more lines, each read from a figure another page already prints.

Gate lines 1-4 are pinned here; line 5 is a person's read on staging. A rupee figure is rounded
once, half away from zero. Every figure below was worked by hand on a made-up record before the run.

[K] The clock line ("Three more to look at"). Made-up Crude options trades, each on its own
    day, all closed the same day:

    The clock page sums each trade's own printed figure (rounded once), so:
      10:00  12 trades x -50.40, each -50:  -600, per trade -₹50   the most trades
      11:00   8 trades x +30.25, each +30:  +240, per trade +₹30
      13:00   2 trades x +500:            +1,000, per trade +₹500, but 2 is under the clock's
                                          hatch of 5, so it is never the most a trade
    One book, so the clock page leads with it. The busiest hour is 10:00 (12 trades); the
    most a trade among the hours the clock does not hatch is 11:00 (+30 against -50).
    The line: "Crude options: your most trades were opened at 10:00, −₹50 a trade. The most
    a trade came at 11:00, +₹30." Each figure opens that hour's trades on the clock list.
    ("best hour" is a verdict word no screen may say: tests/helpers/no_claims.py.)

    Where the busiest hour is also the most a trade: 10:00 as 12 x +50.40 (each +50, per trade +₹50),
    11:00 as 8 x -30.25 (each -30, per trade -₹30), 13:00 as before (hatched, so +₹500 is never
    the most a trade). "Crude options: your most trades were opened at 10:00, +₹50 a trade,
    also the most a trade." Only the one figure, so only the one link.

[M] The money line. Thirty made-up STOCK trades, each on its own day, each +10.40 before
    charges, charged STT 4.10 and brokerage 2.55 (6.65 a trade), so each is +3.75 after:

      before charges  30 x 10.40 = 312.00;  per trade 10.40, rounded +₹10
      charges         30 x  6.65 = 199.50;  per trade  6.65, rounded ₹7 (.65 is over half, up)
      STT 123.00 is larger than brokerage 76.50: the largest part is STT.
    The line: "₹7 a trade in charges, against +₹10 a trade before them. The largest part was
    STT." With 29 trades, under the charges page's own minimum of 30 for "a trade pays", the
    line is not said.

[W] The wins and losses line. Forty made-up Crude options trades, each on its own day:

      10 winners  +200 each, each open 6 minutes  (360 seconds)
      30 losers   -100 each, each open 18 minutes (1,080 seconds)
    Win rate 10 of 40 = 25 of 100; break-even 100 / (200 + 100) = 33.3, so the book is under
    it and Wins and losses is marked (it is still said in the list for a reader of it). The math page's typical
    (median) holds: losers 1,080 s = 18 min, winners 360 s = 6 min. The line: "Typically your
    losers stayed open 18 min, your winners 6 min." Each figure opens that side's trades in the
    book on the math list.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape

from services.production.api import heroes as H
from services.production.api import home_groups as HG
from services.production.api import home_money
from services.production.api import scope_facts as SF
from services.production.charges import waterfall
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as sc
from tests.helpers import no_claims as NC
from tests.helpers.scope_chapters import IMP
from tests.unit.api.templating import template_env

D = Decimal
START = date(2026, 1, 1)


def trip(n: int, net: str, at: str = "10:00", minutes: int = 10, option: bool = True) -> mx.Trip:
    """Made-up trade n, on its own day, open for ``minutes``."""
    day = (START + timedelta(days=n)).isoformat()
    symbol = "CRUDEOIL" if option else "INFY"
    entry = datetime.fromisoformat(f"{day}T{at}:00+05:30")
    exit_ts = entry + timedelta(minutes=minutes)
    lines = () if option else (mx.TradeLine(symbol, "EQ", "Buy", 1, None, None, D(net)),)
    return mx.Trip(
        f"{symbol}-{day}-{at}",
        symbol,
        day,
        entry,
        exit_ts,
        int((exit_ts - entry).total_seconds()),
        D(net),
        1,
        sc.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=option,
        lines=lines,
    )


def untimed(trips: list[mx.Trip]) -> list[mx.Trip]:
    """The same trades as a day-level file gives them: the day, no time (metrics.has_times)."""
    out = []
    for x in trips:
        midnight = datetime.fromisoformat(f"{x.trading_day}T00:00:00+05:30")
        out.append(
            mx.Trip(
                x.trip_id,
                x.symbol,
                x.trading_day,
                midnight,
                midnight,
                0,
                x.net,
                1,
                sc.RiskUnitSourceV1.PREMIUM_PAID,
                is_option=x.is_option,
                lines=x.lines,
            )
        )
    return out


def words(html: str) -> str:
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", str(html))).split())
    return re.sub(r" ([.,;:])", r"\1", text)


def record(trips: list[mx.Trip], wf=None) -> H.Record:
    return H.Record(trips, IMP, SF.record_context(trips, wf), {})


def group(trips: list[mx.Trip], name: str) -> dict:
    return next(g for g in HG.groups(record(trips), None) if g["name"] == name)


def rest_said(g: dict) -> str:
    env = template_env(
        {"probe.html": '{% from "scope/_start_here.html" import rest_said %}{{ rest_said(g) }}'}
    )
    return env.get_template("probe.html").render(g=g)


# ---------- [K] the clock line ----------


def clock_trips(busiest_best: bool = False) -> list[mx.Trip]:
    ten, eleven = ("50.40", "-30.25") if busiest_best else ("-50.40", "30.25")
    trips = [trip(i, ten, "10:00") for i in range(12)]
    trips += [trip(20 + i, eleven, "11:00") for i in range(8)]
    trips += [trip(40 + i, "500", "13:00") for i in range(2)]
    return trips


def test_the_clock_line_names_the_busiest_hour_beside_the_most_a_trade():
    said = words(rest_said(group(clock_trips(), "Clock")))
    assert said == (
        "Crude options: your most trades were opened at 10:00, −₹50 a trade. "
        "The most a trade came at 11:00, +₹30."
    )


def test_each_clock_figure_opens_that_hours_trades():
    html = rest_said(group(clock_trips(), "Clock"))
    hrefs = re.findall(r'<a class="figure-link" href="([^"]+)"', html)
    assert hrefs == [
        "/mirror/fact/clock/trades?book=Crude+options&amp;hour=10",
        "/mirror/fact/clock/trades?book=Crude+options&amp;hour=11",
    ]
    # the busiest hour is the best: one figure, one link
    html = rest_said(group(clock_trips(busiest_best=True), "Clock"))
    hrefs = re.findall(r'<a class="figure-link" href="([^"]+)"', html)
    assert hrefs == ["/mirror/fact/clock/trades?book=Crude+options&amp;hour=10"]


def test_a_hatched_hour_is_never_the_most_a_trade_and_the_busiest_hour_can_be():
    said = words(rest_said(group(clock_trips(busiest_best=True), "Clock")))
    assert (
        said
        == "Crude options: your most trades were opened at 10:00, +₹50 a trade, also the most a trade."
    )


def test_a_record_with_no_trade_times_shows_the_missing_state_on_the_clock_line():
    said = words(rest_said(group(untimed(clock_trips()), "Clock")))
    assert "most trades" not in said
    assert "most a trade" not in said
    assert said == "Not in your file: trade times"


# ---------- [M] the money line ----------


def charged(n: int = 30):
    trips = [trip(i, "3.75", option=False) for i in range(n)]
    entries = [
        waterfall.TripCharge(
            x.trip_id,
            x.trading_day,
            D("10.40"),
            "calculated",
            {"STT": D("4.10"), "BROKERAGE": D("2.55")},
        )
        for x in trips
    ]
    wf = waterfall.build(entries, trips)
    return trips, wf


def money_line(n: int = 30) -> str:
    trips, wf = charged(n)
    beat = home_money.beat(trips, SF.record_context(trips, wf), wf, gross_only=False)
    env = template_env(
        {
            "probe.html": '{% from "scope/_money_per_trade.html" import per_trade_line %}'
            "{{ per_trade_line(mb) }}"
        }
    )
    return env.get_template("probe.html").render(mb=beat)


def test_the_money_line_puts_charges_a_trade_beside_before_charges_a_trade():
    assert words(money_line()) == (
        "₹7 a trade in charges, against +₹10 a trade before them. The largest part was STT."
    )


def test_the_money_lines_figures_open_the_charges_page():
    hrefs = re.findall(r'<a class="figure-link" href="([^"]+)"', money_line())
    assert hrefs and all(h.startswith("/mirror/fact/charges") for h in hrefs)


def test_under_the_charges_pages_minimum_the_money_line_is_not_said():
    assert "a trade in charges" in words(money_line(30))
    assert words(money_line(29)) == ""


# ---------- [W] the wins and losses line ----------


def held_trips() -> list[mx.Trip]:
    trips = [trip(i, "200", minutes=6) for i in range(10)]
    return trips + [trip(10 + i, "-100", minutes=18) for i in range(30)]


def test_the_wins_and_losses_line_says_the_losers_typical_hold_beside_the_winners():
    said = words(rest_said(group(held_trips(), "Wins and losses")))
    assert said.endswith("Typically your losers stayed open 18 min, your winners 6 min.")


def test_each_hold_opens_its_sides_trades_in_the_book():
    html = rest_said(group(held_trips(), "Wins and losses"))
    hrefs = re.findall(r'<a class="figure-link" href="([^"]+)"', html)
    assert hrefs[-2:] == [
        "/mirror/fact/math/trades?book=Crude+options&amp;result=losers",
        "/mirror/fact/math/trades?book=Crude+options&amp;result=winners",
    ]


def test_no_hold_line_without_trade_times():
    said = words(rest_said(group(untimed(held_trips()), "Wins and losses")))
    assert "stayed open" not in said


def test_no_hold_line_under_the_books_minimum():
    few = [trip(i, "200", minutes=6) for i in range(5)] + [
        trip(10 + i, "-100", minutes=18) for i in range(20)
    ]
    said = words(rest_said(group(few, "Wins and losses")))
    assert "stayed open" not in said


# ---------- gate 4: the words ----------

BANNED = re.compile(
    r"would have|would've|saved|could have|because|due to|caused|led to|score|grade|"
    r"should|mistake|discipline",
    re.I,
)


def test_the_three_lines_carry_no_would_have_no_cause_word_and_no_score():
    for line in (
        words(rest_said(group(clock_trips(), "Clock"))),
        words(money_line()),
        words(rest_said(group(held_trips(), "Wins and losses"))),
    ):
        assert line and not BANNED.search(line), line
        assert not NC.verdict_words_in(line), line
        assert "highest a trade" not in line, line
        assert not [w for w in NC.NEVER_USED if re.search(rf"\b{re.escape(w)}\b", line.lower())]


def test_colour_only_on_rupees_in_the_three_lines():
    holds = rest_said(group(held_trips(), "Wins and losses")).split("Typically", 1)[1]
    assert "num--" not in holds  # a time is ink, never a gain or loss colour
    for html in (rest_said(group(clock_trips(), "Clock")), money_line()):
        for tone in re.findall(r'class="num num--\w+">([^<]*(?:<a[^>]*>[^<]*</a>)?)', html):
            assert "₹" in tone
