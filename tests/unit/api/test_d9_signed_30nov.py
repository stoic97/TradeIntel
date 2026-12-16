"""TICKET-1081: the copy seat's last signatures, on main and on the rendered page.

Signed by the copy owner on TICKET-1081:
  30 Nov 09:13  Execution row 3: "where the market moved your way", singular and plural.
  30 Nov 09:13  Execution row 4: shown only when the trades its "usual" is taken from reach the
                minimum the kept line needs for a rate (30, mx.CLOCK_MINIMUM_TRADES); at or above
                it, shown whatever the count, 0 included. It carries the points tail.
  25 Nov 23:28  The wins chart's year-by-year legend.
  26 Nov 00:59  "The other N days were net" in the singular: "The other day was net".
  25 Nov 16:29  The Market row's contract-month note, singular and plural.

Every record here is made up and worked by hand in the test.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from services.production.api import process as p
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.reveal_page import reveal
from tests.helpers.scope_chapters import chapter_page, readable, trips_from
from tests.helpers.scope_facts import fact_page

TAIL = "in the underlying's points, not your option's price."


def text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).replace("\xa0", " ").split())


# ---------- Made-up records, written here (a test file may not import another test file) ----------

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
START = date(2026, 3, 2)


def trip(tid: str, net, minutes: int, i: int = 0) -> mx.Trip:
    """One option trade in NIFTY, held ``minutes``; five trades a day."""
    entry = datetime(2026, 3, 2, 9, 30, tzinfo=IST) + timedelta(days=i // 5)
    leave = entry + timedelta(minutes=minutes)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=minutes * 60,
        net=D(str(net)),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("NIFTY", "OPT", "Buy", 1, None, None, D(str(net))),),
    )


def bars(underlying="NIFTY", way=None, took=None, reason=None):
    return p.Bars(
        underlying=underlying,
        way=None if way is None else D(str(way)),
        took=None if took is None else D(str(took)),
        reason=reason,
    )


def record(n=30, way=100, took=34, minutes=60):
    """``n`` trades held an hour, each moved ``way`` points his way and closed ``took`` his way."""
    trips = [trip(f"t{i}", 500, minutes, i) for i in range(n)]
    return trips, {t.trip_id: bars("NIFTY", way, took) for t in trips}


def execution(trips, figures):
    return next(r for r in p.build(p.Reading(trips, figures=figures)) if r.key == "execution")


def words(row) -> str:
    return " ".join(
        unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(ln.text)))).strip()
        for ln in row.lines
    )


def market_days(n: int) -> list[date]:
    out, d = [], START
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def market_trip(tid: str, day: date, net) -> mx.Trip:
    entry = datetime.combine(day, datetime.min.time()).replace(hour=10, tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol="CRUDEOIL",
        trading_day=day.isoformat(),
        entry_ts=entry,
        exit_ts=entry + timedelta(minutes=60),
        holding_seconds=3600,
        net=D(str(net)),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("CRUDEOIL", "OPT", "Buy", 1, None, None, D(str(net))),),
    )


def market_record(underlying="CRUDEOIL", prefix="c", n_days=30):
    """One trade a day for ``n_days``; day i's range is 100 + 10 i points."""
    trips, figures, stored = [], {}, {}
    for i, d in enumerate(market_days(n_days)):
        t = market_trip(f"{prefix}{i}", d, 100)
        trips.append(t)
        figures[t.trip_id] = p.Bars(underlying, D(50), D(10), None)
        stored[(underlying, d.isoformat())] = D(str(100 + 10 * i))
    return trips, figures, stored


def market(trips, figures, ranges):
    return next(
        r for r in p.build(p.Reading(trips, figures=figures, ranges=ranges)) if r.key == "market"
    )


# ---------- Execution row 3: "where" ----------


def test_one_trade_reads_where_the_market_moved_your_way():
    said = words(execution(*record(n=1)))
    assert (
        "In NIFTY: 1 trade held 45 minutes or more where the market moved your way: too few for a rate."
        in said
    )
    assert "that the market moved" not in said


def test_the_plural_reads_where_too():
    said = words(execution(*record(n=29)))
    assert (
        "In NIFTY: 29 trades held 45 minutes or more where the market moved your way: too few for a rate."
        in said
    )
    assert "that the market moved" not in said


# ---------- Execution row 4: when the gave-back line shows, and its tail ----------


def back_lines(row):
    return [ln for ln in row.lines if ln.key.startswith("gave-back-")]


def test_the_minimum_is_the_kept_lines_minimum():
    assert p.RATE_AT == mx.CLOCK_MINIMUM_TRADES == 30


def test_on_a_one_trade_record_the_line_is_not_shown():
    # One trade: "your usual" would be that trade's own move. Below 30, not shown.
    row = execution(*record(n=1))
    assert back_lines(row) == []
    assert "your usual" not in words(row)
    assert "too few for a rate" in words(row)  # the kept line already says why


def test_on_three_trades_with_one_loss_the_line_is_not_shown():
    # Ways 10, 20, 30; the 30 lost. His usual would be the middle of three moves (20), and the
    # loss went more than it: shown or hidden by how many trades it rests on, never by what it counted.
    trips = [trip("a", 100, 60, 0), trip("b", 100, 60, 1), trip("c", -100, 60, 2)]
    figures = {"a": bars("NIFTY", 10, 5), "b": bars("NIFTY", 20, 5), "c": bars("NIFTY", 30, -5)}
    row = execution(trips, figures)
    assert back_lines(row) == []
    assert "closed at a loss" not in words(row)


def test_at_the_minimum_with_a_count_of_0_the_line_shows_with_its_tail():
    # 30 trades, each moved 100 points his way and made money: his usual is 100, none went more
    # than it and none closed at a loss, so the count is 0 and the line still shows.
    row = execution(*record(n=30))
    (back,) = back_lines(row)
    said = text(str(back.text))
    assert said == (
        "In NIFTY, 0 trades went more than your usual 100 points your way and closed at a loss, "
        + TAIL
    )


def test_twenty_nine_trades_is_still_below_the_minimum():
    assert back_lines(execution(*record(n=29))) == []


def test_above_the_minimum_the_count_reads_with_its_tail():
    # Ways 10, 20, ..., 300: his usual is (150 + 160) / 2 = 155; above it 160..300, and the five
    # losses among those (TICKET-1010's worked record).
    trips = [trip(f"m{i}", -100 if i in (16, 18, 20, 22, 24) else 100, 60, i) for i in range(30)]
    figures = {t.trip_id: bars("NIFTY", 10 * (i + 1), 5) for i, t in enumerate(trips)}
    (back,) = back_lines(execution(trips, figures))
    assert text(str(back.text)) == (
        "In NIFTY, 5 trades went more than your usual 155 points your way "
        "and closed at a loss, " + TAIL
    )


# ---------- The wins chart's year-by-year legend (25 Nov 23:28) ----------

LEGEND = (
    "Solid line: how many of 100 trades made money that year. Dashed line: how many of 100 "
    "needed to make money to break even. Every book is on the same scale. A year with fewer "
    "than 30 trades is left out, so the line breaks there."
)


def test_the_year_by_year_legend_reads_the_signed_words():
    from services.production.api.app import TEMPLATES

    wg = SimpleNamespace(
        bars=[SimpleNamespace(book="Options", line="", counts="", svg="")],
        years=[SimpleNamespace(book="Options", counts="", svg="", thin="")],
        table="",
    )
    said = text(TEMPLATES.env.get_template("scope/_wins_gap.html").render(wg=wg))
    assert LEGEND in said
    assert "you win" not in said and "break even at" not in said


# ---------- "The other day was net" (26 Nov 00:59) ----------


def day(d: str, net: int, k: int = 0) -> mx.Trip:
    entry = datetime.fromisoformat(f"{d}T10:00:00+05:30") + timedelta(minutes=20 * k)
    return mx.Trip(
        f"{d}-{k}",
        "CRUDEOIL",
        d,
        entry,
        entry + timedelta(minutes=10),
        600,
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(),
    )


def days_of(nets_by_day: list[tuple[str, int]], per_day: int = 6) -> list[mx.Trip]:
    return [day(d, net, k) for d, net in nets_by_day for k in range(per_day)]


# Six days of six trades each (36 trades, over the chapters' minimum), and every day makes money:
# +10, +20, +30, +40, +50, +60 a trade. With no losing day there is no share of losses, so the
# share is not a percentage (Appendix A) and the second sentence is used. The five worst are the
# five smallest days; the one other day is +360.
SIX = days_of([(f"2026-01-{i + 5:02d}", 10 * (i + 1)) for i in range(6)])
# Seven: one more day at +70 a trade. Two other days, +360 and +420.
SEVEN = days_of([(f"2026-01-{i + 5:02d}", 10 * (i + 1)) for i in range(7)])


def test_the_reveal_says_the_other_day_in_the_singular():
    said = readable(reveal(SIX))
    assert "The other day was net" in said
    assert "The other 1 days" not in said and "1 days" not in said


def test_the_reveal_keeps_the_plural():
    assert "The other 2 days were net" in readable(reveal(SEVEN))


def test_the_worst_days_fact_says_the_other_day_in_the_singular():
    said = text(fact_page("worst-days", SIX))
    assert "The other day was net" in said
    assert "1 days" not in said
    assert "The other 2 days were net" in text(fact_page("worst-days", SEVEN))


def test_the_worst_days_card_says_the_other_day_in_the_singular():
    said = " ".join(text(chapter_page(n, SIX)) for n in (1, 2, 3, 4))
    assert "The other day was net" in said
    assert "The other 1 days" not in said


def test_the_fixture_records_still_reach_the_second_sentence():
    # The wording test's made-up history (six days) is one other day: it now reads the singular.
    worst = text(fact_page("worst-days", trips_from([10, 20, 30, 40, 50, 60])))
    assert "The other day was net" in worst


# ---------- The Market row's contract-month note (25 Nov 16:29) ----------


def test_one_trade_on_another_contract_month_is_left_out_in_the_signed_words():
    trips, figures, stored = market_record(underlying="CRUDEOIL", prefix="c")
    odd = market_trip("odd", market_days(1)[0], 900)
    figures[odd.trip_id] = p.Bars("CRUDEOIL", None, None, p.MONTH_REASON)
    row = market(trips + [odd], figures, stored)
    assert "1 trade on a different contract month from the market series is left out." in row.notes


def test_two_trades_on_another_contract_month_read_in_the_plural():
    trips, figures, stored = market_record(underlying="CRUDEOIL", prefix="c")
    odd = [market_trip(f"odd{i}", market_days(1)[0], 900) for i in range(2)]
    for t in odd:
        figures[t.trip_id] = p.Bars("CRUDEOIL", None, None, p.MONTH_REASON)
    row = market(trips + odd, figures, stored)
    assert (
        "2 trades on a different contract month from the market series are left out." in row.notes
    )
    assert not any("the series doesn't follow" in n for n in row.notes)


@pytest.mark.parametrize("record_", ["exec", "market"])
def test_the_new_words_pass_the_claims_check(record_):
    from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED

    if record_ == "exec":
        said = words(execution(*record(n=30))).lower()
    else:
        trips, figures, stored = market_record(underlying="CRUDEOIL", prefix="c")
        odd = market_trip("odd", market_days(1)[0], 900)
        figures[odd.trip_id] = p.Bars("CRUDEOIL", None, None, p.MONTH_REASON)
        said = " ".join(market(trips + [odd], figures, stored).notes).lower()
    said += " " + LEGEND.lower() + " the other day was net"
    assert not [w for w in NEVER_USED if re.search(rf"\b{re.escape(w)}\b", said)]
    assert not [c for c, _why in CLAIM_PATTERNS if re.search(c, said)]
