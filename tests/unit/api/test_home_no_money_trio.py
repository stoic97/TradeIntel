"""TICKET-1506: Home's Know your numbers no longer repeats the money trio.

rikk's gate (comment 19482). Scope's first page tells the money story (the ruling of 26 Dec
2026); Home says it in one line, "Charges took ₹C of your ₹R result ›", that opens
/mirror#money. Know your numbers still drew Gross P&L, Charges and Net P&L tiles above that
line, so Home said the trio twice. Those three tiles go; every other tile stays, and a
Global-only record and the sample still render with their own states.

Gate lines 1-3 are pinned here; line 4 (no new words) by the wording tests; line 5 is a
person's read on staging.

The records are made up. Every figure below was worked by hand before the run.

[A] The charged record: three WIDGETOIL option round trips (100 bought at 52.00, sold at 57.00:
    gross +500 each) on 30 Sep, 1 Oct and 2 Oct 2024, the two 1 Oct fills priced at 55.595178
    each (worked by hand in tests/unit/charges/test_charges_switched_on.py):

      before them  3 x 500                  = 1,500.00, printed +₹1,500
      charges      2 x 55.595178            = 111.190356
      the result   1,500 - 111.190356       = 1,388.809644, printed +₹1,388
      the charges as the charges page prints them: 1,500 - 1,388 = ₹112

    Home's line: "Charges took ₹112 of your +₹1,388 result ›".
    Scope's money beat: "Before charges +₹1,500 Charges, calculated −₹112 Your result +₹1,388".

[G] tests/helpers/timeless_record.GLOBAL_TEXT: 12 days x 3 contract-days, each 10.00 in charges.
      charges 36 x 10.00 = ₹360; the result 4,500.00 - 360.00 = +₹4,140.
    Home's line: "Charges took ₹360 of your +₹4,140 result ›".
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from tests.helpers import timeless_record as TR
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload, upload_client

TRIO = ("Gross P&L", "Charges", "Net P&L")
GENERAL = ["Total trades", "Volume", "Trading days", "Best trade", "Worst trade", "Biggest drop"]
PERFORMANCE = [
    "Batting average",
    "Needed to break even",
    "Win/loss ratio",
    "Average win",
    "Average loss",
    "Profit factor",
    "In/out average",
    "Per trade",
    "Longest losing run",
]
LINE = re.compile(r'<a class="hs-spot[^"]*" href="([^"]+)">(.*?)</a>', re.S)
TILE = re.compile(r'<(a|div) class="(hs-cell[^"]*)"(?: href="([^"]*)")?>(.*?)</\1>', re.S)
LABEL = re.compile(r'<span class="hs-cell__label">(.*?)</span>\s*<span class="hs-cell__row">', re.S)

# 1464's signed words (rikk, D9 on that ticket), as a Global-only Home says them.
BANNER_DHAN = "Your Dhan file shows each day's trades, not each trade or its time."
CHIP_SAID = "No trade times"


def words(html: str) -> str:
    html = re.sub(r"<(script|style|svg)[^>]*>.*?</\1>", " ", html, flags=re.S)
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())
    return re.sub(r" ([.,;:])", r"\1", text)


def _round_trip(day: str) -> list[str]:
    contract = "WIDGETOIL 17 OCT 6950 CALL"
    return [
        f"{day},10:00:00,{contract},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
        f"{day},10:30:00,{contract},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    ]


CHARGED_FILE = (
    "\n".join(
        [
            "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,"
            "Trade Value,Status",
            *(r for d in ("2024-09-30", "2024-10-01", "2024-10-02") for r in _round_trip(d)),
        ]
    )
    + "\n"
).encode()


@pytest.fixture()
def charged(engine):
    """The charged record [A], uploaded through the real route."""
    client = upload_client(engine)
    assert upload(client, content=CHARGED_FILE, name="tradebook_charges.csv").status_code in (
        302,
        303,
    )
    return client


@pytest.fixture()
def global_only(engine):
    """[G]: a Global Transactions record alone, no trade times."""
    client = upload_client(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", ("global.csv", TR.GLOBAL_TEXT.encode(), "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


def _numbers(html: str) -> str:
    start = html.index('<section class="card hs-sec hs-numbers')
    return html[start : html.index("</section>", start)]


def _panel(section: str, title: str) -> str:
    start = section.index(f'<h3 class="label hs-panel__title">{title}</h3>')
    end = section.find('<h3 class="label hs-panel__title">', start + 1)
    return section[start : end if end != -1 else len(section)]


def _tiles(panel: str) -> list[dict]:
    out = []
    for found in TILE.finditer(panel):
        label = LABEL.search(found[4])
        assert label is not None, found[0][:200]
        out.append(
            {
                "label": words(label[1]).removesuffix(" ⓘ"),
                "cls": found[2].split(),
                "href": found[3],
                "said": words(found[4]),
            }
        )
    return out


# ---------- gate 1: the trio is said once, on Scope; Home keeps the one line ----------


def test_know_your_numbers_draws_no_gross_charges_or_net_tile(charged):
    section = _numbers(charged.get("/").text)
    labels = [
        t["label"] for title in ("General", "Performance") for t in _tiles(_panel(section, title))
    ]
    for gone in TRIO:
        assert gone not in labels, labels


def test_the_one_line_stays_and_opens_where_the_money_went(charged):
    html = charged.get("/").text
    lines = LINE.findall(_numbers(html))
    assert len(lines) == 1, lines
    href, said = lines[0]
    assert href == "/mirror#money"
    assert words(said) == "Charges took ₹112 of your +₹1,388 result ›"  # [A]


def test_homes_money_figures_are_the_line_alone_in_know_your_numbers(charged):
    # The negative space: no tile draws a rupee figure for the trio, nor the strong Net tile.
    section = _numbers(charged.get("/").text)
    outside_line = LINE.sub("", section)
    assert "hs-cell--total" not in outside_line
    assert "₹1,500" not in words(outside_line)  # [A] before charges
    assert "₹112" not in words(outside_line)  # [A] the charges
    assert "₹1,388" not in words(outside_line)  # [A] the result


def test_scope_still_tells_the_trio(charged):
    said = words(charged.get("/mirror").text)
    assert re.search(
        r"Before charges \+₹1,500 Charges, calculated −₹112 Your result \+₹1,388", said
    ), said  # [A]


# ---------- gate 2: every other tile is unchanged, and opens what it counts ----------


def test_the_other_tiles_stay_in_their_order(charged):
    section = _numbers(charged.get("/").text)
    assert [t["label"] for t in _tiles(_panel(section, "General"))] == GENERAL
    assert [t["label"] for t in _tiles(_panel(section, "Performance"))] == PERFORMANCE


def test_every_remaining_figure_opens_a_page_that_renders(charged):
    section = _numbers(charged.get("/").text)
    for title in ("General", "Performance"):
        for tile in _tiles(_panel(section, title)):
            if tile["said"].endswith("—"):  # no figure to open
                continue
            assert tile["href"], tile
            assert charged.get(tile["href"]).status_code == 200, tile


def test_general_leaves_no_hole_and_a_phone_still_shows_eight(charged):
    section = _numbers(charged.get("/").text)
    general = _tiles(_panel(section, "General"))
    # A two-column grid: an odd count of half-width tiles leaves a gap beside the last one.
    halves = [t for t in general if "hs-cell--wide" not in t["cls"]]
    assert len(halves) % 2 == 0, [t["label"] for t in general]
    shown = [
        t["label"]
        for title in ("General", "Performance")
        for t in _tiles(_panel(section, title))
        if "hs-cell--extra" not in t["cls"]
    ]
    assert len(shown) == 8, shown
    phone_general = [t for t in general if "hs-cell--extra" not in t["cls"]]
    assert len([t for t in phone_general if "hs-cell--wide" not in t["cls"]]) % 2 == 0


# ---------- gate 3: a Global-only record and the sample still render ----------


def test_a_global_only_home_renders_with_its_states_and_the_line(global_only):
    response = global_only.get("/")
    assert response.status_code == 200
    said = words(response.text)
    assert BANNER_DHAN in said
    assert said.count(CHIP_SAID) == 3, said  # the style, the hold, the hour
    assert "Know your numbers" not in said  # left off a record with no single trades
    lines = LINE.findall(response.text)
    assert len(lines) == 1 and lines[0][0] == "/mirror#money"
    assert words(lines[0][1]) == "Charges took ₹360 of your +₹4,140 result ›"  # [G]


def test_the_sample_still_renders_where_the_money_went():
    response = worlds.signed_out().get("/sample")
    assert response.status_code == 200
    assert 'id="money"' in response.text
    assert "Where the money went" in words(response.text)
