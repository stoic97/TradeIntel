"""TICKET-1359: on a phone (320, 360 and 390 wide), Home's signed-in bar keeps the mark, the
email and "Guide me" on one line with a gap, the email cut with an ellipsis where it does not
fit and "Guide me" on one line; and "How long you held" fits inside the screen with no
page-wide sideways scroll. Desktop (1280) is unchanged, and no words change.

TICKET-1421: at 320 the file's day under the broker's name was cut mid-number with no ellipsis;
the broker line now gives way by its name, then its logo, and shows the day whole or not at all.

The new Home's top row (1362) replaced that bar, and the bar's own stylesheet is retired; the
same promises are read on the top row's rules in pages/home.css: the broker line in the email's
place, his initial, and Guide me.

Checked in headless Chromium on a local server with a made-up account; these tests pin the
rules that make it true. The widths below are worked by hand from the tokens (a phone's gutter
is --space-4, 16px; the rail's dashes sit 2px apart in a chapter and 6px between chapters),
not read back from a rendered page.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CSS = ROOT / "services/production/api/static/css"
HOME = CSS / "pages/home.css"
HELD = CSS / "pages/held.css"
APP = CSS / "app.css"

PHONES = (320, 360, 390)
GUTTER = 16  # --gutter-phone, var(--space-4)
IN_CHAPTER, BETWEEN_CHAPTERS = 2, 6  # .rail__group gap, .rail__segs gap (app.css)


def _blocks(css: str) -> list[tuple[str, str]]:
    """Top-level (prelude, body) pairs, comments removed; a body may hold nested rules."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, depth, start, prelude = [], 0, 0, ""
    for i, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                prelude, start = css[start:i].strip(), i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                out.append((prelude, css[start:i]))
                start = i + 1
    return out


def _phone_rules(css: str, below: int) -> dict[str, str]:
    """Every rule inside an @media (max-width: N) with N under ``below``, by selector."""
    rules: dict[str, str] = {}
    for prelude, body in _blocks(css):
        m = re.fullmatch(r"@media \(max-width: (\d+)px\)", prelude)
        if m and int(m.group(1)) < below:
            for selector, decls in _blocks(body):
                for one in selector.split(","):
                    rules[one.strip()] = rules.get(one.strip(), "") + decls
    return rules


def _css(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _has(decls: str, prop: str, value: str) -> bool:
    return re.search(rf"(^|;)\s*{re.escape(prop)}:\s*{re.escape(value)}\s*(;|$)", decls) is not None


# --- Home's bar ---------------------------------------------------------------------------


def test_the_bar_holds_the_mark_the_broker_his_initial_and_guide_me_in_that_order(client):
    """TICKET-1362: Home's bar is its new top row (home/_top_row.html): the mark, the broker
    line, his initial (which opens his account, his name for a screen reader) and Guide me. No
    page draws the old record bar any more."""
    html = client.get("/").text
    row = re.search(r'<div class="hs-actions__who">(.*?)</div>', html, re.S).group(1)
    mark = row.index('class="lockup-link"')
    you = row.index('class="hs-avatar"')
    guide = row.index('class="tour-open')
    assert mark < you < guide
    assert ">Guide me</button>" in row
    assert 'class="stage__bar stage__bar--record"' not in html


def test_on_a_phone_the_broker_line_gives_way_with_an_ellipsis():
    rules = _phone_rules(_css(HOME), 600)
    line = rules.get(".hs-actions__who .hs-chipline", "")
    for prop, value in (("overflow", "hidden"), ("white-space", "nowrap")):
        assert _has(line, prop, value), (prop, value)
    state = rules.get(".hs-chipline__state", "")
    for prop, value in (("min-width", "0"), ("overflow", "hidden"), ("text-overflow", "ellipsis")):
        assert _has(state, prop, value), (prop, value)


def test_on_a_phone_guide_me_never_shrinks_and_the_row_stays_one_line():
    rules = _phone_rules(_css(HOME), 600)
    assert _has(rules.get(".hs-actions__guide", ""), "flex", "none")
    assert _has(rules.get(".hs-actions__who", ""), "flex-wrap", "nowrap")
    assert re.search(r"\.hs-avatar \{[^}]*\bflex: none;", _css(HOME))


def test_on_a_phone_the_three_sit_apart():
    assert re.search(
        r"\.hs-actions__who \{[^}]*\bgap: var\(--space-2\) var\(--space-3\);", _css(HOME)
    )


# --- How long you held --------------------------------------------------------------------


def test_on_a_phone_the_held_label_wraps_and_the_columns_close_up():
    rules = _phone_rules(_css(HELD), min(PHONES) + 200)
    assert _has(rules.get(".held__table td:first-child", ""), "white-space", "normal")
    for cell in (".held__table th + th", ".held__table td + td"):
        assert _has(rules.get(cell, ""), "padding-left", "var(--space-1)"), cell


def test_the_reports_rail_fits_the_narrowest_phone(client):
    """The rail of dashes above every report page has one more page since 1294. At 320 its
    dashes, at their phone minimum width, and the gaps between them must fit inside the
    gutters, or the whole page scrolls sideways."""
    html = client.get("/mirror/fact/held").text
    segs = html.count('class="rail__seg')
    groups = html.count('class="rail__group"')
    assert segs >= 22 and groups >= 2
    rules = _phone_rules(_css(APP), 1024)
    m = re.search(r"min-width:\s*(\d+)px", rules.get(".rail__seg", ""))
    assert m, "a phone minimum for .rail__seg"
    least = segs * int(m.group(1)) + (segs - groups) * IN_CHAPTER
    least += (groups - 1) * BETWEEN_CHAPTERS
    assert least <= min(PHONES) - 2 * GUTTER, least


def test_every_row_with_trades_still_opens_its_trades(client):
    html = client.get("/mirror/fact/held").text
    table = re.search(r'<table class="table held__table">(.*?)</table>', html, re.S).group(1)
    hrefs = re.findall(r'<a class="link" href="([^"]+)">', table)
    assert hrefs
    for href in hrefs:
        assert client.get(href.replace("&amp;", "&")).status_code == 200


# --- The broker line never cuts the file's day ---------------------------------------------
# At 320 the day under the broker's name read "23 Dec 202", cut with no ellipsis.
# A day is one unit: the broker's name is what gives way with an ellipsis, then the logo, and
# at the very least the day goes whole; the day itself is never shrunk or cut.
#
# Widths measured in headless Chromium (IBM Plex Sans, as served), not read from this CSS:
# "23 Dec 2026" at the phone's 12px is 70px wide; the logo is 20px with a 6px column gap. The
# broker line is 13px, so its container widths below are in that em.
LINE_EM = 13
DAY_PX, LOGO_PX, COLUMN_GAP = 70, 20, 6


def _container_rules(css: str, name: str) -> list[tuple[float, dict[str, str]]]:
    """(max-width in px, rules by selector) for each @container <name> (max-width: N)."""
    out = []
    for prelude, body in _blocks(css):
        m = re.fullmatch(rf"@container {name} \(max-width: ([\d.]+)(em|px)\)", prelude)
        if m:
            width = float(m.group(1)) * (LINE_EM if m.group(2) == "em" else 1)
            rules = {}
            for selector, decls in _blocks(body):
                for one in selector.split(","):
                    rules[one.strip()] = rules.get(one.strip(), "") + decls
            out.append((width, rules))
    return out


def test_on_a_phone_the_brokers_name_gives_way_and_the_day_keeps_its_width():
    rules = _phone_rules(_css(HOME), 600)
    name = rules.get(".hs-chipline__name", "")
    for prop, value in (("min-width", "0"), ("overflow", "hidden"), ("text-overflow", "ellipsis")):
        assert _has(name, prop, value), (prop, value)
    assert _has(rules.get(".hs-chipline__short", ""), "flex", "none")


def test_the_day_is_never_cut_with_an_ellipsis_or_clipped_on_its_own():
    """The day is shown whole or not at all: no rule anywhere lets it shrink or cut."""
    css = re.sub(r"/\*.*?\*/", "", _css(HOME), flags=re.S)
    for selector, decls in re.findall(r"([^{}]*)\{([^{}]*)\}", css):
        if "hs-chipline__short" in selector:
            assert "text-overflow" not in decls, selector
            assert not re.search(r"(^|;)\s*overflow:", decls), selector


def test_on_the_narrowest_phones_the_broker_line_is_a_container():
    rules = _phone_rules(_css(HOME), 400)
    line = rules.get(".hs-actions__who .hs-chipline", "")
    assert _has(line, "container", "hs-chipline / inline-size"), line


def test_when_the_line_is_too_narrow_the_logo_goes_then_the_day_goes_whole():
    steps = _container_rules(_css(HOME), "hs-chipline")
    logo = [w for w, r in steps if _has(r.get(".hs-chipline .broker-logo", ""), "display", "none")]
    day = [w for w, r in steps if _has(r.get(".hs-chipline__short", ""), "display", "none")]
    assert logo and day, steps
    # The logo goes while the logo, its gap and the whole day would not fit beside each other.
    assert min(logo) >= LOGO_PX + COLUMN_GAP + DAY_PX, logo
    # The day goes only once the line could not hold it alone.
    assert min(day) >= DAY_PX and max(day) < min(logo), day
    # With the logo gone, the name and the day take both columns, so no empty column is left.
    spans = [r for w, r in steps if w == min(logo)][0]
    for one in (".hs-chipline__name", ".hs-chipline__short"):
        assert _has(spans.get(one, ""), "grid-column", "1 / -1"), one
