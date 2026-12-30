"""A trade list says when its rounded rows don't add up to its exact Total (rikk's ruling of 28 Dec
2026, option (b)).

Each trade row keeps its own rounding, so a trade prints the same figure on every page. The Total
stays exact, cut once, and equals the figure that opened the list. Only on a list where the rows as
printed don't add up to the Total, one line under the rows reads NOTE below.

Every figure here was worked by hand before the run. A rupee figure is rounded once, half away
from zero (1497), and a trade is the step of its day's running result, both as printed.

[P] Paise, each trade on its own day (no charges):

      held past the day   4 x +0.50 INFY shares, 1-4 Jun 2026, each held two days
                          each row +0.50, half way, away from zero: +1; rows +4;
                          exact +2.00, printed +2
      closed the same day 2 x +1.00 Crude options, 1-2 Jul 2026
                          each row +1; rows +2; exact +2.00, printed +2
      the result          exact +4.00, printed +4; the rows add up to 4 + 2 = +6, two rupees over

    The lists that print a Total the rows miss, each by two rupees:
      every trade                 rows +6, Total +4 (the result)
      Stocks and ETFs, alone      rows +4, Total +2 (its row on Scope home)
      held past the day, alone    rows +4, Total +2 (its part of the result)
    (Under main's cut toward zero each held row was 0, so the rows fell two short: 2 / 0 / 0.)
    The lists whose rows do add up, so no line:
      Crude options, alone        rows +2, Total +2
      closed the same day, alone  rows +2, Total +2

[W] Whole rupees: the same record with +1.00 for every trade. Every list's rows add up.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.api import trade_list as TL
from tests.helpers import worlds
from tests.helpers.scope_chapters import IMP
from tests.helpers.scope_home_verdict import t
from tests.unit.api.templating import template_env

NOTE = "Each trade is rounded to the rupee; the total is worked exactly."

ROW = re.compile(r'<span class="trade__net[^"]*">([^<]+)</span>')
NEXT = re.compile(r'<a class="btn btn--secondary btn--block" href="([^"]+)">Show the next 100</a>')
TOTAL = re.compile(r'<p class="trade-total">.*?<span class="num[^"]*">([^<]+)</span></p>', re.S)


def rupees(printed: str) -> Decimal:
    """A printed rupee figure as a number: "+₹1,234", "−₹7", "₹0"."""
    text = unescape(printed).strip().replace("\u2212", "-").replace("₹", "").replace(",", "")
    return Decimal(text)


def words(html: str) -> str:
    html = re.sub(r"<(script|style|svg)[^>]*>.*?</\1>", " ", html, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def record(held: str, same: str):
    trips = [t(f"2026-06-0{i}", held, "INFY", is_option=False, held_days=2) for i in range(1, 5)]
    trips += [t(f"2026-07-0{i}", same) for i in range(1, 3)]
    return SF.record_context(trips)


def list_page(ctx: dict, query: dict) -> str:
    """The trades page of every trade, as routes_mirror renders it, without the app."""
    chapter, index = S.chapter_of(TL.EVERY_TRADE)
    return (
        template_env()
        .get_template("scope/trades.html")
        .render(
            title="The trades behind this",
            listing=TL.listing(TL.EVERY_TRADE, ctx, query, {}),
            chapter=chapter,
            index=index,
            fact=S.named(TL.EVERY_TRADE, 1),
            fact_href="/mirror",
            head=None,
            imp=IMP,
            none_why=None,
        )
    )


def printed(html: str) -> tuple[list[Decimal], Decimal]:
    """The list's rows and its Total, as the page prints them."""
    total = TOTAL.search(html)
    assert total is not None, "the list ends with its Total"
    return [rupees(r) for r in ROW.findall(html)], rupees(total[1])


PAISE_MISSED = [
    pytest.param({}, Decimal(6), Decimal(4), id="every trade"),
    pytest.param({"book": "Stocks and ETFs"}, Decimal(4), Decimal(2), id="a book"),
    pytest.param({"overnight": "overnight"}, Decimal(4), Decimal(2), id="held past the day"),
]


@pytest.mark.parametrize(("query", "rows", "total"), PAISE_MISSED)
def test_a_list_whose_rounded_rows_miss_its_exact_total_says_why_under_the_rows(query, rows, total):
    html = list_page(record("0.50", "1.00"), query)  # [P]
    got_rows, got_total = printed(html)
    assert (sum(got_rows, Decimal(0)), got_total) == (rows, total)
    assert words(html).count(NOTE) == 1
    assert html.index(NOTE) > html.rindex('class="trade__net'), "the line is under the rows"


@pytest.mark.parametrize(("query", "rows", "total"), PAISE_MISSED)
def test_each_row_keeps_its_own_figure_and_the_total_stays_the_figure_that_opened_it(
    query, rows, total
):
    got_rows, got_total = printed(list_page(record("0.50", "1.00"), query))  # [P]
    assert got_total == total
    # Every row here prints +1: the four held +0.50 trades each round on their own, and the
    # same-day +1.00 trades are whole. Each list prints only its own rows.
    assert got_rows and set(got_rows) == {Decimal(1)}, "each held trade prints its own +0.50 as +1"


@pytest.mark.parametrize(
    "query",
    [
        pytest.param({"book": "Crude options"}, id="a book that adds up"),
        pytest.param({"overnight": "same-day"}, id="closed the same day"),
    ],
)
def test_a_list_whose_rows_add_up_to_its_total_has_no_line(query):
    html = list_page(record("0.50", "1.00"), query)  # [P]
    got_rows, got_total = printed(html)
    assert sum(got_rows, Decimal(0)) == got_total == Decimal(2)
    assert NOTE not in words(html)


@pytest.mark.parametrize(
    "query",
    [{}, {"book": "Stocks and ETFs"}, {"overnight": "overnight"}, {"overnight": "same-day"}],
)
def test_on_a_record_in_whole_rupees_no_list_has_the_line(query):
    html = list_page(record("1.00", "1.00"), query)  # [W]
    got_rows, got_total = printed(html)
    assert sum(got_rows, Decimal(0)) == got_total
    assert NOTE not in words(html)


def test_start_here_s_parts_open_lists_whose_rows_add_up_so_no_line(engine):
    """Start here's figures are read from their trades as printed: the rows add up to the Total."""
    client = worlds.client_from(worlds.demo(), engine)
    assert client is not None
    home = client.get("/mirror").text
    card = home[home.index("data-start-here") :]
    card = card[: card.index("</section>")]
    hrefs = sorted({unescape(h) for h in re.findall(r'href="([^"]+/trades[^"]*)"', card)})
    assert hrefs, "Start here opens its trades"
    for href in hrefs:
        got_rows, got_total, path = [], None, href
        while path:  # every page of the list: the Total is all its trades'
            html = client.get(path).text
            rows, got_total = printed(html)
            got_rows += rows
            assert NOTE not in words(html), path
            more = NEXT.search(html)
            path = href.split("?")[0] + unescape(more[1]) if more else None
        assert sum(got_rows, Decimal(0)) == got_total, href
