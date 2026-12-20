"""TICKET-1298: P&L on rule breaches is the report's own net, and each figure opens its trades.

Two rulings by rikk, 19 Dec 2026:

1. P&L on rule breaches sums the per-trade net every other page prints (``scope_map.trade_nets``:
   after the charges his file states or Scope worked out, where it has them), never a second net.
   It says "after charges" only when charges are included, and the report's "before charges"
   otherwise.
2. The score and the governed count open the trade list filtered to exactly the governed trades,
   through the list's own filters (``/mirror/fact/risk/trades?rules=governed``).

The words are D9-signed on 1309 (comment 18608, signed in 18609). Every tradebook here is made up
(the synthetic WIDGETOIL contract, 100 a lot); each figure's arithmetic is beside it.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from services.production.api import scope_map as SM
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.day_limit_page import tradebook
from tests.helpers.read_again import words as _words
from tests.helpers.upload import upload

GOVERNED_HREF = "/mirror/fact/risk/trades?rules=governed"
MINUS = "−"


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page).replace(" .", ".")).strip()


def main_of(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def rupees(text: str) -> int:
    """A printed result ("−₹1,234", "+₹56", "₹0") as whole rupees."""
    sign = -1 if text.startswith((MINUS, "-")) else 1
    return sign * int(re.sub(r"[^\d]", "", text))


def declare_most_trades(engine, on: str, most: int = 1) -> None:
    """At most ``most`` trades in a day, declared at 09:00 India time on ``on``, before that day's
    first trade (09:30): it governs that day and every day after, never a day before."""
    year, month, dom = (int(p) for p in on.split("-"))
    with make_session(engine) as sess:
        trader_id = sess.scalars(select(m.Trader.id).order_by(m.Trader.id)).first()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader_id,
                text=f"At most {most} trades in a day",
                declared_at=datetime(year, month, dom, 3, 30, tzinfo=UTC),
                factor="most_trades",
                value=most,
                applies_from=on,
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()


def breach_lead(said: str) -> re.Match:
    found = re.search(
        r"([+−]?₹[\d,]+) on the (\d+) (trades?) that broke a rule, (after|before) charges\.",
        said,
    )
    assert found, said
    return found


def broke_rows(page: str) -> list[int]:
    """Each result in the "Broke a rule" list, as printed."""
    table = page.split('id="broke"', 1)[1].split("</table>", 1)[0]
    rows = re.findall(r"<tr><td>.*?</tr>", table, re.DOTALL)
    return [
        rupees(_words(re.findall(r"<td[^>]*>(.*?)</td>", r, re.DOTALL)[3]).strip()) for r in rows
    ]


def figure_links(said_html: str, before: str) -> list[str]:
    """The figure links in the sentence that ends with ``before``."""
    sentence = said_html.split(before, 1)[0].rsplit("<p", 1)[1]
    return re.findall(r'<a class="figure-link[^"]*" href="([^"]+)"', sentence)


def strikes_listed(page: str) -> set[int]:
    """The strikes of the trades a trade list draws: each made-up trade has its own strike."""
    return {int(s) for s in re.findall(r"\b([5-7]\d{3}) C(?:E|ALL)\b", main_of(page))}


# ---------- ruling 1: the printed net, labelled as the report labels it ----------

# 16 Oct 2026, which the charge table prices, so Scope works the charges out (the file has none):
#   5201  09:30 buy 10.00, 10:00 sell 14.00   +400 gross   first trade: kept
#   5202  10:30 buy  9.00, 11:00 sell  2.00   -700 gross   second trade: broke the rule
PRICED = [
    ("2026-10-16", "09:30:00", 5201, "BUY", "10.00"),
    ("2026-10-16", "10:00:00", 5201, "SELL", "14.00"),
    ("2026-10-16", "10:30:00", 5202, "BUY", "9.00"),
    ("2026-10-16", "11:00:00", 5202, "SELL", "2.00"),
]


def test_where_scope_worked_out_the_charges_it_says_after_charges_and_sums_the_printed_nets(
    client, engine
):
    assert upload(client, content=tradebook(PRICED)).status_code == 303
    declare_most_trades(engine, "2026-10-16")
    with make_session(engine) as sess:
        assert any(c.source == "calculated" for c in sess.scalars(select(m.TripCharge)))
        trips, _ = loader.load_for(sess, sess.scalars(select(m.Trader)).one())
    printed = SM.trade_nets(trips)
    breach = next(t for t in trips if "5202" in t.instrument)
    # The breach is the -700 move less the charges Scope worked out, as every page prints it.
    assert breach.gross == Decimal("-700")
    expected = int(printed[breach.trip_id])
    assert expected < -700, "the charges are in the figure"

    page = client.get("/rules/kept").text
    lead = breach_lead(words(main_of(page)))
    assert lead.group(4) == "after"
    assert rupees(lead.group(1)) == expected
    # One breach reads "the 1 trade", and the list's rows add up to the figure.
    assert (lead.group(2), lead.group(3)) == ("1", "trade")
    assert broke_rows(page) == [expected]


# 10 Sep 2024, before the charge table starts, and no charges in the file: every net is gross.
#   10 Sep  5000  -1500   before the rule (declared 11 Sep): never governed, never listed
#   12 Sep  5101   +400   first trade: kept
#           5102   -700   second: broke
#           5103   +200   third: broke
# Governed 3 (under 30: no score); breach -700 + 200 = -500, before charges.
UNPRICED = [
    ("2024-09-10", "09:30:00", 5000, "BUY", "20.00"),
    ("2024-09-10", "10:00:00", 5000, "SELL", "5.00"),
    ("2024-09-12", "09:30:00", 5101, "BUY", "10.00"),
    ("2024-09-12", "10:00:00", 5101, "SELL", "14.00"),
    ("2024-09-12", "10:30:00", 5102, "BUY", "9.00"),
    ("2024-09-12", "11:00:00", 5102, "SELL", "2.00"),
    ("2024-09-12", "11:30:00", 5103, "BUY", "3.00"),
    ("2024-09-12", "12:00:00", 5103, "SELL", "5.00"),
]


def test_with_no_charges_it_says_before_charges_and_a_rule_never_reaches_back(client, engine):
    assert upload(client, content=tradebook(UNPRICED)).status_code == 303
    declare_most_trades(engine, "2024-09-11")
    page = client.get("/rules/kept").text
    said = words(main_of(page))
    lead = breach_lead(said)
    assert lead.group(4) == "before"
    assert rupees(lead.group(1)) == -500
    assert (lead.group(2), lead.group(3)) == ("2", "trades")
    assert broke_rows(page) == [-700, 200]
    assert "Not enough trades yet: 3 of 30 trades." in said
    # The trade of 10 Sep opened before the rule: it is on neither list.
    assert strikes_listed(page) == {5101, 5102, 5103}


def test_under_thirty_the_governed_count_opens_exactly_the_governed_trades(client, engine):
    assert upload(client, content=tradebook(UNPRICED)).status_code == 303
    declare_most_trades(engine, "2024-09-11")
    main = main_of(client.get("/rules/kept").text)
    assert figure_links(main, "of <span") == [GOVERNED_HREF]
    listed = client.get(GOVERNED_HREF)
    assert listed.status_code == 200
    # 3 of the record's 4 trades: the kept one and the two that broke, never the 10 Sep trade.
    assert "3 of 4 trades." in words(main_of(listed.text))
    assert strikes_listed(listed.text) == {5101, 5102, 5103}


# ---------- ruling 2: the score and the governed count open their trades ----------


def _weekdays(start: date, n: int) -> list[str]:
    out, day = [], start
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


DAYS = _weekdays(date(2024, 9, 2), 17)  # 2 to 24 Sep 2024: before the charge table, no charges
# Two trades a day, each +100 (buy 5.00, sell 6.00), strikes 6000 + day and 6100 + day; on the
# first four days a third, -150 (buy 6.00, sell 4.50), strike 7000 + day. The rule, at most 2 trades
# in a day, is declared on the second day, so day 0's three trades are never governed.
# Governed: 32 (days 1-16, two each) + 3 third trades (days 1-3) = 35 of the record's 38.
# Kept 32; Rule adherence 32 x 100 / 35 = 91.43, half up 91. Breach 3 x -150 = -450, before charges.
BUSY = [
    row
    for i, day in enumerate(DAYS)
    for row in [
        (day, "09:30:00", 6000 + i, "BUY", "5.00"),
        (day, "10:00:00", 6000 + i, "SELL", "6.00"),
        (day, "10:30:00", 6100 + i, "BUY", "5.00"),
        (day, "11:00:00", 6100 + i, "SELL", "6.00"),
        *(
            [
                (day, "11:30:00", 7000 + i, "BUY", "6.00"),
                (day, "12:00:00", 7000 + i, "SELL", "4.50"),
            ]
            if i < 4
            else []
        ),
    ]
]
GOVERNED = {6000 + i for i in range(1, 17)} | {6100 + i for i in range(1, 17)} | {7001, 7002, 7003}


def test_the_score_and_the_governed_count_open_exactly_the_governed_trades(client, engine):
    assert upload(client, content=tradebook(BUSY)).status_code == 303
    declare_most_trades(engine, DAYS[1], most=2)
    main = main_of(client.get("/rules/kept").text)
    said = words(main)
    assert "Kept your rules on 91 of every 100 trades." in said
    assert "32 of 35 trades kept every rule that applied to them." in said
    assert rupees(breach_lead(said).group(1)) == -450
    # The score opens the governed trades; so does the governed count ("of 35"); the kept count
    # still opens the kept list on the page.
    assert figure_links(main, "of every") == [GOVERNED_HREF]
    assert figure_links(main, "trades kept every rule") == ["#kept", GOVERNED_HREF]
    listed = client.get(GOVERNED_HREF)
    assert listed.status_code == 200
    assert "35 of 38 trades." in words(main_of(listed.text))
    assert strikes_listed(listed.text) == GOVERNED
