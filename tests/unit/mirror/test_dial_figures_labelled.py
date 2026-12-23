"""TICKET-843 - the dial's slice serials read as part of the figures.

Gate, as narrowed by Rikk's rulings of 5 Nov 2026:
1-3. No serial on any dial (the hub and the four chapters); handoff s.164 records the change (Q1 a).
4.   Every chapter-dial figure carries its unit or label in its own block. A %, x, rupee sign or
     hh:mm counts as the unit (Q3 a). down reads "N trades" (TICKET-827's), unread "N of M rows read",
     risk "N of M trades", not-told shows its name only, no figure (Q2).
5.   Story-card numbers stay.
6.   No dial slice holds a lone one-character number.
The hub's figures are TICKET-823's (Read/Open); here the hub is held to gates 1 and 6 only.
The chapter pages no longer draw a dial (1242: only Scope home does; test_one_dial), so gate 4's
chapter-dial figures have no page left to be read on.
"""

import re
from pathlib import Path

import pytest

HUB = "/mirror"
TEXT = re.compile(r'<text class="([^"]*)"[^>]*>(.*?)</text>', re.DOTALL)
SLICE = re.compile(r'<a class="scope__slice[^"]*"[^>]*>(.*?)</a>', re.DOTALL)
HANDOFF = Path(__file__).resolve().parents[3] / "docs/product/scope_engineering_handoff_v1.md"


def _dial(html: str) -> str:
    start = html.index('class="scope')
    return re.search(r"<svg.*?</svg>", html[start:], re.DOTALL).group(0)


def _words(body: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()


def _slices(svg: str) -> list[dict]:
    """Each slice: its name (drawn after the link) and the text inside its link."""
    names = [_words(b) for c, b in TEXT.findall(svg) if c.split()[0] == "scope__name"]
    blocks = [
        [(c.split()[0], _words(b)) for c, b in TEXT.findall(inner)] for inner in SLICE.findall(svg)
    ]
    assert names and len(names) == len(blocks), "one name per slice"
    out = []
    for name, texts in zip(names, blocks, strict=False):
        fig = " ".join(w for c, w in texts if c in ("scope__figure", "scope__figure-tail") and w)
        out.append({"name": name, "texts": texts, "figure": fig})
    return out


@pytest.mark.parametrize("url", [HUB])
def test_no_dial_draws_a_slice_serial(client, url):
    svg = _dial(client.get(url).text)
    assert "scope__number" not in svg
    assert not re.search(r'<a class="scope__slice[^"]*"[^>]*aria-label="\d', svg)


@pytest.mark.parametrize("url", [HUB])
def test_no_dial_slice_holds_a_lone_one_character_number(client, url):
    for s in _slices(_dial(client.get(url).text)):
        # A count under its bar in a mini (chart__label, TICKET-1036) labels the bar, beside the
        # figure that says its unit: it is the chart's, not a figure the slice states.
        lone = [w for c, w in s["texts"] if c != "chart__label" and re.fullmatch(r"\d", w)]
        assert not lone, f"{url} / {s['name']}: {lone}"


def test_story_cards_keep_their_numbers(client):
    html = client.get("/mirror/chapter/4").text
    assert re.findall(r'<span class="story-card__num">(\d+)</span>', html) == ["1", "2", "3"]


def test_the_handoff_records_that_the_serial_came_off():
    text = HANDOFF.read_text(encoding="utf-8")
    assert "slice number on its own line" not in text
    assert "TICKET-843" in text
