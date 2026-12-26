"""Scope home as a trader reads its figures: the headline, the dial's centre and each row of Your
books, for the tests that check one figure is printed one way everywhere (1200, 1216).

The page tells one story: the headline is the result in one line ("Your trades lost ₹38."), and
Your books is the chart, a row per book. A year of a book is read from that book's row with the
year chosen in the report filter: home has no by-year line.
"""

from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import urlencode

from tests.helpers.read_again import words

MONEY = r"[+−-]?₹[\d,]+"
ROW = re.compile(r'<li class="books-chart__row" data-book="([^"]+)"[^>]*>(.*?)</li>', re.S)
RESULT = re.compile(r'<span class="books-chart__result[^"]*">(.*?)</span></p>', re.S)
CENTRE = re.compile(r'<text class="scope__centre-figure"[^>]*><tspan[^>]*>(.*?)</tspan>')
HEADLINE = re.compile(r'<h1 class="[^"]*home__verdict[^"]*">(.*?)</h1>', re.S)


def rupee(said: str) -> Decimal:
    return Decimal(said.replace("−", "-").replace("₹", "").replace(",", "").replace("+", ""))


def text_of(fragment: str) -> str:
    return re.sub(r"<[^>]+>", "", fragment).strip()


def choose(client, book: str = "", period: str = "all") -> None:
    client.get(
        "/mirror/filter?" + urlencode({"period": period, "book": book, "next": "/mirror"}),
        follow_redirects=False,
    )


def read_home(client) -> dict:
    """The headline's figure (signed), the dial's centre, and each book's row on the chart (the
    instruments a pooled row opens are not rows of their own)."""
    html = client.get("/mirror").text
    centre = CENTRE.search(html)
    assert centre, "the dial has its centre figure"
    chart = html.split('id="books-chart-other"', 1)[0]
    rows = {}
    for name, row in ROW.findall(chart):
        figure = RESULT.search(row)
        assert figure, name
        rows[name] = rupee(text_of(figure.group(1)))
    said = words(HEADLINE.search(html).group(1))
    headline = re.fullmatch(
        r"Your trades (lost|made) (₹[\d,]+) ?\.|Your trades came out level ?\.", said
    )
    assert headline, said
    sign = -1 if headline.group(1) == "lost" else 1
    return {
        "centre": rupee(text_of(centre.group(1))),
        "headline": sign * rupee(headline.group(2)) if headline.group(2) else Decimal(0),
        "rows": rows,
        "said": words(html),
    }


def years_of(client, book: str, years: tuple[str, ...]) -> dict[str, Decimal]:
    """The book's row with each year chosen, then the filter back on every book over every year."""
    out = {}
    for year in years:
        choose(client, book, year)
        out[year] = read_home(client)["rows"][book]
    choose(client)
    return out
