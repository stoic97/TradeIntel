"""TICKET-1199: on "Your size after a loss", each row opens its own trades.

Found in train-4 UAT: the "After a loss" and "After a win" rows linked nowhere, though the trade
list's `after` filter worked. They now link the way How fast you went back in and Same way again
link theirs (`see_all_href(key, after=...)`), in the table and in the chart's legend. Following a
row's link shows exactly that row's trades. The record is the made-up contract fixture: 27 trades
after a loss, 3 after a win.
"""

from __future__ import annotations

import re

from services.production.api import scope_map as S

ARTICLE = r'<article class="trade">'


def _main(html: str) -> str:
    return re.search(r"<main.*?</main>", html, re.DOTALL).group(0)


def _table_row(main: str, label: str) -> str:
    table = re.search(r'<table class="table ch-table">.*?</table>', main, re.DOTALL).group(0)
    rows = [r for r in re.findall(r"<tr>.*?</tr>", table, re.DOTALL) if f">{label}<" in r]
    assert len(rows) == 1, f"one table row for {label!r}"
    return rows[0]


def test_each_row_links_its_group_and_the_link_opens_exactly_its_trades(client):
    main = _main(client.get("/mirror/fact/size").text)
    legend = re.search(r'<div class="legend">.*?</div>', main, re.DOTALL).group(0)
    for label, side in (("After a loss", "loss"), ("After a win", "win")):
        href = S.see_all_href("size", after=side)
        assert href == f"/mirror/fact/size/trades?after={side}"

        row = _table_row(main, label)
        assert f'<a class="link" href="{href}">{label}</a>' in row, (
            f"the {label!r} table row links its trades"
        )
        count = int(
            re.search(r'<td class="table__num num">([\d,]+)</td>', row).group(1).replace(",", "")
        )
        assert count > 0

        assert re.search(rf'<a class="link" href="{re.escape(href)}">{label} ', legend), (
            f"the {label!r} legend item links its trades"
        )

        listed = client.get(href)
        assert listed.status_code == 200
        assert len(re.findall(ARTICLE, listed.text)) == count, (
            f"{label!r} opens exactly its {count} trades"
        )


def test_the_two_groups_together_are_the_whole_list(client):
    every = len(re.findall(ARTICLE, client.get("/mirror/fact/size/trades").text))
    loss = len(re.findall(ARTICLE, client.get(S.see_all_href("size", after="loss")).text))
    win = len(re.findall(ARTICLE, client.get(S.see_all_href("size", after="win")).text))
    assert loss and win and loss + win == every
