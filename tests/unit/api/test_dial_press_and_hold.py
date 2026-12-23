"""Press-and-hold on the dial says, on a phone, what a laptop's hover says.

1242's gate line 3: "Press-and-hold on a phone, or hover on a laptop, says what he will see
there." A laptop showed each wedge's hover title; a phone browser shows no title on a long press,
so a phone showed nothing. Now Scope home carries one line under the dial, hidden, that
static/js/dial-hold.js fills on a press-and-hold of a wedge or the centre with that link's own
title: the same words, signed on 1242 (comments 18830, 18851):

    a wedge:   "{hero title}: {its blocks' titles}", e.g. "Scope into your clock: ..."
    the centre: "Basics: Where your money went"

A plain tap still opens the hero screen in one tap: the script stops a click only after a hold.
Without the script nothing changes, and the list under the dial carries each wedge's words for a
screen reader. The line wraps at any width, since Wins and losses names every block of every
book (18851).

Read on the demo upload (made-up trades) and the sample (an invented trader with two books).
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from services.production.api import scope_map as SM
from tests.helpers import worlds

STATIC = Path("services/production/api/static")
SCRIPT = (STATIC / "js/dial-hold.js").read_text(encoding="utf-8")
APP_CSS = (STATIC / "css/app.css").read_text(encoding="utf-8")
SLICE = re.compile(r'<a class="scope__slice[^"]*" href="([^"]*)"[^>]*><title>([^<]*)</title>')
CENTRE = re.compile(r'<a class="scope__centre-link" href="([^"]*)"[^>]*><title>([^<]*)</title>')
OPENS = {"behaviour", "after-loss", "wins-and-losses", "clock"}  # the hero screen each wedge opens


@pytest.fixture()
def homes(engine) -> dict[str, str]:
    client = worlds.client_from(worlds.demo(), engine)
    assert client is not None
    return {
        "/mirror": client.get("/mirror").text,
        "/sample": worlds.signed_out().get("/sample").text,
    }


def stage_of(html: str) -> str:
    """The navy stage from the dial down: both dials, the line, and the Start here card."""
    assert html.count('<div class="stage__dial" data-dial-hold>') == 1
    return html.split('<div class="stage__dial" data-dial-hold>', 1)[1].split("</header>", 1)[0]


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_the_home_with_the_dial_carries_the_line_and_its_script(homes, path):
    html = homes[path]
    assert re.search(r'<script src="/static/js/dial-hold\.js[^"]*" defer></script>', html)
    stage = stage_of(html)
    assert '<p class="dial-hold" role="status" aria-live="polite" hidden></p>' in stage
    assert stage.count('<svg class="scope__svg"') == 2  # the phone dial and the desktop dial


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_every_wedge_and_the_centre_carry_the_signed_words_the_hold_shows(homes, path):
    stage = unescape(stage_of(homes[path]))
    hero_of = {h.title: h.key for h in SM.HEROES}
    for size in stage.split('<div class="scope scope--desktop">'):  # phone, then desktop
        wedges = SLICE.findall(size)
        assert len(wedges) == 4
        keys = set()
        for href, title in wedges:
            name, _, blocks = title.partition(": ")
            assert name in hero_of and blocks, title  # "{hero title}: {its blocks' titles}"
            assert href.endswith(f"/hero/{hero_of[name]}"), (href, title)
            keys.add(hero_of[name])
        assert keys == OPENS
        [(href, title)] = CENTRE.findall(size)
        assert title == "Basics: Where your money went"
        assert href.endswith("/hero/money")


def test_the_sample_names_every_block_of_both_books_on_wins_and_losses(homes):
    """The long one (18851): every block title across the sample's two books, all of it."""
    [title] = {
        t
        for _, t in SLICE.findall(unescape(stage_of(homes["/sample"])))
        if t.startswith("Scope into your wins and losses: ")
    }
    assert "Crude options: your win rate against break-even" in title
    assert "NIFTY options: your win rate against break-even" in title
    assert len(title) > 200  # long enough that it must wrap at 390 px


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_without_hover_or_script_the_list_says_what_each_wedge_opens(homes, path):
    html = unescape(homes[path])
    rows = re.findall(r'<li class="home-groups__row[^"]*" data-group="([^"]+)">(.*?)</li>', html)
    assert {key for key, _ in rows} == OPENS  # a row per wedge, keyed by the screen it opens
    titles = {t for _, t in SLICE.findall(unescape(stage_of(homes[path])))}
    for key, row in rows:
        said = re.findall(r'<span class="visually-hidden home-groups__opens"> ([^<]+)</span>', row)
        assert len(said) == 1 and said[0] in titles, (key, said)


# ---------- the script: a hold shows the words, a tap still opens the screen ----------


def test_the_script_reads_each_links_own_title():
    assert '.querySelectorAll(".scope__slice, .scope__centre-link")' in SCRIPT
    assert 'a.querySelector("title")' in SCRIPT and "line.textContent = said" in SCRIPT


def test_a_hold_is_a_touch_held_past_a_moment_and_a_mouse_keeps_its_hover():
    assert re.search(r"HOLD_MS = [3-6]\d\d;", SCRIPT)
    assert 'if (e.pointerType === "mouse") return;' in SCRIPT
    for ends in ("pointerup", "pointercancel", "pointerleave"):
        assert f'a.addEventListener("{ends}", stop);' in SCRIPT


def test_only_a_hold_is_kept_from_opening_and_a_plain_tap_goes_through():
    """Every preventDefault sits behind "this link was just held" (or still being held, for the
    phone's own long-press menu); nothing else stops a tap."""
    stops = [line.strip() for line in SCRIPT.splitlines() if "preventDefault" in line]
    assert stops == [
        "if (held === a || timer) { e.preventDefault(); stop(); show(a); }",
        "if (held === a) { e.preventDefault(); held = null; }",
    ]
    assert "held = null;\n        timer = setTimeout" in SCRIPT  # every new press starts clear


def test_the_phone_menu_gives_way_and_the_line_wraps_at_any_width():
    assert "-webkit-touch-callout: none" in APP_CSS
    rule = re.search(r"^\.dial-hold \{([^}]*)\}", APP_CSS, re.MULTILINE)[1]
    assert "overflow-wrap: anywhere" in rule and "white-space: normal" in rule
    assert "max-width: 100%" in rule
    # its own row under the dial, never squeezed in beside it
    assert "flex: 1 0 100%" in rule
    assert ".stage__dial[data-dial-hold] { flex-wrap: wrap; }" in APP_CSS
    assert not re.search(r"(?<![-\w])width:", rule) and "nowrap" not in rule
    assert re.search(r"^\.dial-hold\[hidden\] \{ display: none; \}", APP_CSS, re.MULTILINE)
