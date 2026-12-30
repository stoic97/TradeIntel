"""TICKET-1503: a chapter's "N facts, counted from your file" and its dial's "of M read" count the
same facts, on the rendered chapter pages for chapters 1-4.

Chapter 1 said "5 facts" above a dial that read "0 of 4 read": the line counted only the desktop
dial's wedges, and Your best trading days has none (ruled on 1224, comment 18562: no fifth
wedge). Ruled on this ticket (rikk, comment 19499, Q2 a): the reading line counts every page in
the chapter, so Chapter 1 reads "of 5", and a trader who reads all five pages sees "5 of 5 read".
The dial keeps its wedges (Q1 a): 4 on desktop, and on a phone the fewer wedges 1002 sized it for.

Pinned values are typed from the ticket, not read back from the code: the pages per chapter
(5, 7, 7, 3) and the wedges per dial are Megha's UAT table and comment 19496's table.
"""

from __future__ import annotations

import re

import pytest

from services.production.api import scope_map as S
from tests.unit.api import figure_pages as P

PAGES = {1: 5, 2: 7, 3: 7, 4: 3}
"""Pages each chapter lists, from the ticket's description and comment 19496."""

WEDGES = {1: (3, 4), 2: (3, 7), 3: (2, 7), 4: (3, 3)}
"""(phone dial, desktop dial) wedges per chapter, from comment 19496's table: kept by Q1 a."""


@pytest.fixture()
def reader():
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    app = create_app()
    client = TestClient(app)
    P._sign_up(client, app.state.engine, "visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    return client


def _facts_line(html: str) -> int:
    found = re.findall(r"(\d+) facts, counted from (?:your file|the sample file)", html)
    assert len(found) == 1, found
    return int(found[0])


def _read_lines(html: str) -> list[tuple[int, int]]:
    return [(int(a), int(b)) for a, b in re.findall(r"(\d+) of (\d+) read", html)]


def _dials(html: str) -> list[str]:
    return re.findall(r'<svg class="scope__svg".*?</svg>', html, flags=re.DOTALL)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_the_facts_line_and_the_dials_read_line_count_the_same_facts(reader, n):
    page = reader.get(f"/mirror/chapter/{n}").text
    assert _facts_line(page) == PAGES[n]
    assert page.count('<a class="story-card') == PAGES[n]
    lines = _read_lines(page)
    assert lines, "the dial says how many of its pages he has read"
    assert {total for _done, total in lines} == {PAGES[n]}, lines


def test_chapter_one_reads_of_five_and_never_of_four(reader):
    page = reader.get("/mirror/chapter/1").text
    assert "0 of 5 read" in page
    assert "of 4 read" not in page


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_the_dials_keep_their_wedges(reader, n):
    """Q1 a: the phone dial keeps fewer wedges, and Chapter 1's desktop dial no fifth one."""
    page = reader.get(f"/mirror/chapter/{n}").text
    counts = sorted(d.count('<a class="scope__slice') for d in _dials(page))
    assert counts == sorted(WEDGES[n]), counts


def test_a_page_off_the_dial_counts_once_read_and_all_five_read_say_five_of_five():
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    app = create_app()
    client = TestClient(app)
    P._sign_up(client, app.state.engine, "visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    assert client.get("/mirror/fact/best-days").status_code == 200
    page = client.get("/mirror/chapter/1").text
    assert "1 of 5 read" in page and "of 4 read" not in page
    for f in S.chapter(1).facts:
        assert client.get(f"/mirror/fact/{f.key}").status_code == 200
    page = client.get("/mirror/chapter/1").text
    assert "5 of 5 read" in page, _read_lines(page)
