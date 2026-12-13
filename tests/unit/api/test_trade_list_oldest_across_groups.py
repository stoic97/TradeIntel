"""TICKET-1193: "Oldest" orders the whole list by when each trade opened, across its groups.

The ruling (17229 on 1059, upheld 12 Dec 2026): "Oldest" on a list of several groups is oldest
across the whole list; the group headings don't split the order. A heading stands where the group
changes and counts the trades under it, up to the next heading, so each heading still adds up to
its rows; a group met again reads "(continued)", as a group split across two pages already does.

Every trade here is made up. The risk list has two groups: a bought option ("Premium paid") and
a share ("Stocks, ETFs and futures: no premium to measure against"), opened in turn, so the two
groups interleave in time. 130 trades: two pages, 100 and 30.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from tests.helpers.upload import upload

HEADER = Path("data/fixtures/duplicates/clean.csv").read_text(encoding="utf-8").splitlines()[0]
OPTION = "WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},{value},Traded"
SHARE = "Widget ETF,{side},DELIVERY,NSE,Equity,10,{price},{value},Traded"
IST = ZoneInfo("Asia/Kolkata")
FIRST = datetime(2026, 8, 3, 9, 0, tzinfo=IST)  # the times are written as IST
LIST = "/mirror/fact/risk/trades"
PREMIUM = "Premium paid"
STOCKS = "Stocks, ETFs and futures: no premium to measure against"
N = 130


def opened(i: int) -> datetime:
    """The i-th trade opens on a weekday, forty a day, eight minutes apart; a share a minute in."""
    day, slot = divmod(i, 40)
    return FIRST + timedelta(days=day + 2 * (day // 5), minutes=8 * slot + (i % 2))


def rows(i: int) -> list[str]:
    start, end = opened(i), opened(i) + timedelta(minutes=4)
    if i % 2 == 0:
        buy = OPTION.format(side="BUY", price="10.00", value="1000.00")
        sell = OPTION.format(side="SELL", price="11.00", value="1100.00")
    else:
        buy = SHARE.format(side="BUY", price="100.00", value="1000.00")
        sell = SHARE.format(side="SELL", price="101.00", value="1010.00")
    return [f"{start:%Y-%m-%d},{start:%H:%M:%S},{buy}", f"{end:%Y-%m-%d},{end:%H:%M:%S},{sell}"]


def follow(client, href: str) -> list[str]:
    pages = []
    while href:
        html = client.get(href).text
        pages.append(html)
        nxt = re.search(r'<a class="btn btn--secondary btn--block" href="([^"]+)">Show the next 100</a>', html)
        href = (LIST + nxt.group(1).replace("&amp;", "&")) if nxt else None
        assert len(pages) <= 5, "the pages never end"
    return pages


def opens_on(html: str) -> list[datetime]:
    """Each row's day and time in, in the order the page draws them."""
    return [datetime.strptime(f"{d} {t}", "%d %b %Y %H:%M").replace(tzinfo=IST)
            for d, t in re.findall(r'<div class="trade__row"><span>([^<]+)</span><span>([^<]+)</span>', html)]


def headings(html: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", h) for h in re.findall(r'<div class="trades__title">(.*?)</div>', html, re.DOTALL)]


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def test_oldest_is_one_time_ordered_sequence_across_both_groups_and_the_page_break(client, engine):
    assert upload(client, content=("\n".join([HEADER, *(r for i in range(N) for r in rows(i))]) + "\n").encode()
                  ).status_code == 303
    for href in (LIST, LIST + "?sort=oldest"):
        pages = follow(client, href)
        assert len(pages) == 2
        assert "Trades 1–100 of 130." in text(pages[0]) and "Trades 101–130 of 130." in text(pages[1])
        every = [o for p in pages for o in opens_on(p)]
        assert every == [opened(i) for i in range(N)]  # one sequence, oldest first, across both groups
        # A heading where the group changes: the groups alternate, so every row has one, counting
        # that one trade; the first of each group names it, the rest say it continues.
        heads = [h for p in pages for h in headings(p)]
        assert len(heads) == N
        assert heads[0].startswith(f"{PREMIUM}1 trade ·") and heads[1].startswith(f"{STOCKS}1 trade ·")
        assert all(h.startswith((f"{PREMIUM} (continued)1 trade ·", f"{STOCKS} (continued)1 trade ·"))
                   for h in heads[2:])


def test_the_other_sorts_still_read_as_one_list_and_page_the_same(client, engine):
    assert upload(client, content=("\n".join([HEADER, *(r for i in range(N) for r in rows(i))]) + "\n").encode()
                  ).status_code == 303
    pages = follow(client, LIST + "?sort=newest")
    assert [len(opens_on(p)) for p in pages] == [100, 30]
    assert [o for p in pages for o in opens_on(p)] == [opened(i) for i in reversed(range(N))]
    assert headings(pages[0])[0].startswith("Newest first130 trades")
