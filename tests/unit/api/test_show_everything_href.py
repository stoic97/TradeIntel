"""TICKET-1184: "Show everything" links to the same page with the filter cleared.

The filter bar and the empty filtered page read the clearing address off the dict that
``report_filter.bar`` builds. Under the key ``clear`` Jinja found the dict's own ``.clear``
method first, so the link's href was the text of a Python object. Each page is read here as a
trader's browser gets it, filtered by period, by book and by both, on a synthetic file:

    NIFTY options      January 2024 and January 2025
    WIDGETOIL options  November 2025

so 2024 with WIDGETOIL options is a choice with no trades in it (the empty filtered page).
"""

from __future__ import annotations

import html
import re
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import pytest

from services.production.api import report_filter as RF
from tests.helpers.contracts import expiry_text
from tests.helpers.read_again import HEADER, send, words
from tests.unit.api import figure_pages

PYTHON_TEXT = ("<built-in method", "object at 0x")
REPORT_PAGES = ("/mirror", "/mirror/reveal", "/numbers", "/process")
SHOW_EVERYTHING = re.compile(r'<a\b[^>]*href="([^"]*)"[^>]*>\s*Show everything\s*</a>')


def _nifty(day: str, side: str, value: int, units: int, time: str) -> str:
    # An expiry the day's own lot entry covers (TICKET-966), from the shared helper.
    expiry = expiry_text("NSE", "NIFTY", date.fromisoformat(day))
    return (
        f"{day},{time},NIFTY {expiry} 20000 CALL,{side},INTRADAY,NSE,Derivative,{units},"
        f"{value / units:.2f},{value:.2f},Traded"
    )


def _widget(day: str, side: str, price: str, time: str) -> str:
    return (
        f"{day},{time},WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{Decimal(price) * 100:.2f},Traded"
    )


FILE = (
    "\n".join(
        [
            HEADER,
            _nifty("2024-01-02", "BUY", 5000, 50, "09:30:00"),
            _nifty("2024-01-02", "SELL", 4500, 50, "09:40:00"),
            _nifty("2025-01-07", "BUY", 7500, 75, "09:30:00"),
            _nifty("2025-01-07", "SELL", 7800, 75, "09:40:00"),
            _widget("2025-11-03", "BUY", "10.00", "11:00:00"),
            _widget("2025-11-03", "SELL", "12.00", "11:30:00"),
        ]
    ).encode()
    + b"\n"
)

FILTERS = {
    "by period": RF.ReportFilter("2024", None),
    "by book": RF.ReportFilter(RF.ALL, "NIFTY options"),
    "by period and book": RF.ReportFilter("2025", "WIDGETOIL options"),
}
EMPTY = RF.ReportFilter("2024", "WIDGETOIL options")
FACT = "math"  # wins and losses: a fact with its own trades page
# Every GET page that reads the record through routes_mirror.load_record, so every page that
# can render the empty filtered page.
EMPTY_PAGES = (
    "/mirror",
    "/mirror/chapter/1",
    f"/mirror/fact/{FACT}",
    f"/mirror/fact/{FACT}/trades",
    "/mirror/day/2024-01-02",
    "/mirror/reveal",
    "/numbers",
    "/process",
)


class Filtered:
    """The client with this filter chosen before every page it opens, so a period or book
    link followed on the way never changes what the next page is filtered to."""

    def __init__(self, client, chosen: RF.ReportFilter):
        self.client, self.chosen = client, chosen

    def get(self, path: str, **kw):
        choose(self.client, self.chosen)
        return self.client.get(path, **kw)


def choose(client, chosen: RF.ReportFilter) -> None:
    """Choose a filter the way the bar does: through /mirror/filter, which sets the cookie."""
    client.get(
        "/mirror/filter?"
        + urlencode({"period": chosen.period, "book": chosen.book or "", "next": "/mirror"}),
        follow_redirects=False,
    )


def cleared(path: str) -> str:
    """The same page with the filter cleared: through /mirror/filter, which forgets the choice
    and comes back to it."""
    return "/mirror/filter?" + urlencode({"period": RF.ALL, "book": "", "next": path})


def kept(path: str) -> str:
    """The page Show everything comes back to: the page alone, or on a trades list the list with
    its own filters kept and its book and page number dropped (TICKET-1377)."""
    base, _, query = path.partition("?")
    if not base.endswith("/trades"):
        return base
    rest = [(k, v) for k, v in parse_qsl(query) if k not in ("book", "page")]
    return base + ("?" + urlencode(rest) if rest else "")


def aimed(href: str) -> tuple:
    """What a /mirror/filter link chooses and the page it comes back to, its query in any order:
    a list writes its filters in its own order, a link that opened it in the link's."""
    query = parse_qs(urlsplit(href).query)
    (back,) = query["next"]
    nxt = urlsplit(back)
    return query.get("period"), query.get("book"), nxt.path, sorted(parse_qsl(nxt.query))


def hrefs(page: str) -> list[str]:
    return [html.unescape(h) for h in SHOW_EVERYTHING.findall(page)]


def python_text(page: str) -> list[str]:
    return [t for t in PYTHON_TEXT if t in page or t in html.unescape(page)]


@pytest.fixture()
def reader(client):
    send(client, FILE)
    return client


@pytest.mark.parametrize("name", FILTERS)
def test_every_filtered_page_links_show_everything_to_itself_cleared(reader, name):
    pages = figure_pages.crawl(Filtered(reader, FILTERS[name]), REPORT_PAGES)
    with_bar = {
        p: body
        for p, (status, body) in pages.items()
        if status == 200 and '<nav class="report-filter"' in body
    }
    assert {"/mirror", "/mirror/reveal", "/numbers", "/process"} <= set(with_bar)
    for kind in ("/mirror/chapter/", "/mirror/fact/", "/mirror/day/"):
        assert any(p.startswith(kind) for p in with_bar), f"no {kind} page was read"
    assert any(p.endswith("/trades") for p in with_bar), "no fact's trades page was read"
    for path, body in with_bar.items():
        assert [aimed(h) for h in hrefs(body)] == [aimed(cleared(kept(path)))], path
    assert {p: python_text(body) for p, (_s, body) in pages.items() if python_text(body)} == {}


@pytest.mark.parametrize("path", EMPTY_PAGES)
def test_the_empty_filtered_page_links_show_everything_to_itself_cleared(reader, path):
    # Every GET page that loads the record serves the empty page when the choice holds no
    # trades, so each is read here: none may pass by not rendering it.
    response = Filtered(reader, EMPTY).get(path)
    assert response.status_code == 200, path
    assert "No trades here" in words(response.text), path
    # the filter bar's link and the page's button, both to this page with the filter cleared
    assert hrefs(response.text) == [cleared(path)] * 2, path
    assert python_text(response.text) == [], path


@pytest.mark.parametrize("chosen", [*FILTERS.values(), EMPTY], ids=[*FILTERS, "empty"])
def test_the_link_opens_the_unfiltered_page(reader, chosen):
    for path in ("/mirror", "/mirror/chapter/1", "/numbers"):
        choose(reader, chosen)
        (href,) = set(hrefs(reader.get(path).text))
        assert href == cleared(path), path
        opened = reader.get(href)
        assert opened.status_code == 200, path
        assert str(opened.url).endswith(path), path
        said = words(opened.text)
        assert "Show everything" not in said and "No trades here" not in said, path
        assert not re.search(r"Showing [^.]*\.", said.split("Counted from your file")[0]), path
