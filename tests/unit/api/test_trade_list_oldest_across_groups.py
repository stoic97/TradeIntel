"""TICKET-1193: with no sort chosen a list keeps its groups, newest first inside each; a sort the
trader chooses orders the whole list, across its groups.

The gate as amended by rikk, as founder, 13 Dec 2026: the default view keeps the groups, each
group's trades newest first, as a broker's trade book reads. A chosen sort (Newest, Oldest, Biggest
loss, ...) is one ordered sequence across the groups, which keeps 1059's ruling (17229, "across the
whole list") for the chosen sort. A heading stands where the group changes and counts the trades
under it, up to the next heading, so each heading still adds up to its rows; a group met again
reads "(continued)", as a group split across two pages already does.

Every trade here is made up. The risk list has two groups: a bought option ("Premium paid") and
a share ("Stocks, ETFs and futures: no premium to measure against"), opened in turn, so the two
groups interleave in time. 130 trades: two pages, 100 and 30.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from itertools import pairwise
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


def lost(i: int) -> int:
    """Rupees off a hundred-rupee gain, spread so the two groups' results interleave."""
    return 3 * ((i * 37) % N)


def rows(i: int) -> list[str]:
    start, end = opened(i), opened(i) + timedelta(minutes=4)
    back = 1000 + 100 - lost(i)  # paid 1000, got this back: up to 287 down
    if i % 2 == 0:
        buy = OPTION.format(side="BUY", price="10.00", value="1000.00")
        sell = OPTION.format(side="SELL", price=f"{back / 100:.2f}", value=f"{back}.00")
    else:
        buy = SHARE.format(side="BUY", price="100.00", value="1000.00")
        sell = SHARE.format(side="SELL", price=f"{back / 10:.2f}", value=f"{back}.00")
    return [f"{start:%Y-%m-%d},{start:%H:%M:%S},{buy}", f"{end:%Y-%m-%d},{end:%H:%M:%S},{sell}"]


def follow(client, href: str) -> list[str]:
    pages = []
    while href:
        html = client.get(href).text
        pages.append(html)
        nxt = re.search(
            r'<a class="btn btn--secondary btn--block" href="([^"]+)">Show the next 100</a>', html
        )
        href = (LIST + nxt.group(1).replace("&amp;", "&")) if nxt else None
        assert len(pages) <= 5, "the pages never end"
    return pages


def opens_on(html: str) -> list[datetime]:
    """Each row's day and time in, in the order the page draws them."""
    return [
        datetime.strptime(f"{d} {t}", "%d %b %Y %H:%M").replace(tzinfo=IST)
        for d, t in re.findall(
            r'<div class="trade__row"><span>([^<]+)</span><span>([^<]+)</span>', html
        )
    ]


def headings(html: str) -> list[str]:
    return [
        re.sub(r"<[^>]+>", "", h)
        for h in re.findall(r'<div class="trades__title">(.*?)</div>', html, re.DOTALL)
    ]


def nets(html: str) -> list[float]:
    """Each row's result as printed, in the order the page draws them."""
    out = []
    for printed in re.findall(r'<span class="trade__net[^"]*">([^<]+)</span>', html):
        value = float(re.sub(r"[^0-9.]", "", printed))
        out.append(-value if printed.strip()[:1] in "−-" else value)
    return out


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def made_up(client):
    assert (
        upload(
            client,
            content=("\n".join([HEADER, *(r for i in range(N) for r in rows(i))]) + "\n").encode(),
        ).status_code
        == 303
    )


def test_the_default_keeps_the_groups_newest_first_inside_each(client, engine):
    made_up(client)
    pages = follow(client, LIST)
    assert len(pages) == 2
    assert "Trades 1–100 of 130." in text(pages[0]) and "Trades 101–130 of 130." in text(pages[1])
    every = [o for p in pages for o in opens_on(p)]
    options, shares = range(0, N, 2), range(1, N, 2)
    assert every == [opened(i) for i in reversed(options)] + [opened(i) for i in reversed(shares)]
    # The groups one after another; the share group runs on to the second page and says so.
    assert [h.split("65 trades")[0] for h in headings(pages[0])] == [PREMIUM, STOCKS]
    assert [h.split("65 trades")[0] for h in headings(pages[1])] == [f"{STOCKS} (continued)"]
    # No sort is chosen, so none is marked as on; each is a link that chooses it.
    assert 'class="trade-sorts__on"' not in pages[0]
    for value in ("newest", "oldest", "biggest-loss", "biggest-win", "longest-held"):
        assert f'href="?sort={value}"' in pages[0]


def across(pages: list[str]) -> None:
    """A heading where the group changes: the first of each group names it, the rest continue."""
    heads = [h for p in pages for h in headings(p)]
    firsts = [h for h in heads if "(continued)" not in h]
    assert len(firsts) == 2 and all(f.startswith((PREMIUM, STOCKS)) for f in firsts)
    assert {f.startswith(PREMIUM) for f in firsts} == {True, False}  # one of each group
    assert len(heads) > 3  # the groups interleave: at least one comes back


def test_a_chosen_oldest_is_one_time_ordered_sequence_across_both_groups_and_the_page_break(
    client, engine
):
    made_up(client)
    pages = follow(client, LIST + "?sort=oldest")
    assert len(pages) == 2
    assert "Trades 1–100 of 130." in text(pages[0]) and "Trades 101–130 of 130." in text(pages[1])
    every = [o for p in pages for o in opens_on(p)]
    assert every == [opened(i) for i in range(N)]  # one sequence, oldest first, across both groups
    # The groups alternate, so every row has a heading, counting that one trade.
    heads = [h for p in pages for h in headings(p)]
    assert len(heads) == N
    assert heads[0].startswith(f"{PREMIUM}1 trade ·") and heads[1].startswith(f"{STOCKS}1 trade ·")
    assert all(
        h.startswith((f"{PREMIUM} (continued)1 trade ·", f"{STOCKS} (continued)1 trade ·"))
        for h in heads[2:]
    )
    assert '<span class="trade-sorts__on" aria-current="true">Oldest</span>' in pages[0]


def test_a_chosen_newest_is_one_time_ordered_sequence_across_both_groups_and_the_page_break(
    client, engine
):
    made_up(client)
    pages = follow(client, LIST + "?sort=newest")
    assert [len(opens_on(p)) for p in pages] == [100, 30]
    assert "Trades 1–100 of 130." in text(pages[0]) and "Trades 101–130 of 130." in text(pages[1])
    assert [o for p in pages for o in opens_on(p)] == [opened(i) for i in reversed(range(N))]
    heads = [h for p in pages for h in headings(p)]
    assert len(heads) == N
    assert heads[0].startswith(f"{STOCKS}1 trade ·") and heads[1].startswith(f"{PREMIUM}1 trade ·")
    assert all("(continued)1 trade ·" in h for h in heads[2:])


def test_a_chosen_biggest_loss_orders_the_whole_list_across_the_groups(client, engine):
    made_up(client)
    pages = follow(client, LIST + "?sort=biggest-loss")
    assert [len(opens_on(p)) for p in pages] == [100, 30]
    results = [n for p in pages for n in nets(p)]
    # The biggest loss first, across both groups; a trade prints to the rupee, so a neighbour may
    # print a rupee apart either way.
    assert len(results) == N and all(b >= a - 1 for a, b in pairwise(results))
    assert results[0] < -250 < 50 < results[-1]
    assert sorted(o for p in pages for o in opens_on(p)) == [
        opened(i) for i in range(N)
    ]  # each trade once
    across(pages)
