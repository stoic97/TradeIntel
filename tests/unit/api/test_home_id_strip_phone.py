"""TICKET-1468: on a phone, Home's Account progress strip (.hs-id) wraps into two columns.

It was a hidden-scrollbar swipe row: at 390 px its content ran 738 px wide in a 390 px row,
the fourth chip was cut through its text and nothing showed the row scrolled. On a phone it is
now a two-column grid inside the normal gutters, every cell as wide as the next, and a long
value wraps in its own cell. From 600 px up the rules are the ones main has (one row from
1024 px).

These tests read the rules in pages/home.css; the rendered edges were measured in a browser at
390 and 360 px (numbers in the PR).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOME = ROOT / "services/production/api/static/css/pages/home.css"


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


def _rules(css: str, media: str | None) -> dict[str, str]:
    """Declarations by selector: top-level when ``media`` is None, else inside every
    ``@media`` block whose prelude matches ``media`` (a regex), joined in file order."""
    rules: dict[str, str] = {}
    for prelude, body in _blocks(css):
        if media is None:
            if prelude.startswith("@"):
                continue
            pairs = [(prelude, body)]
        elif re.fullmatch(media, prelude):
            pairs = _blocks(body)
        else:
            continue
        for selector, decls in pairs:
            for one in selector.split(","):
                rules[one.strip()] = rules.get(one.strip(), "") + ";" + decls
    return rules


PHONE = r"@media \(max-width: (?:599|[1-5]\d\d)px\)"


def _phone() -> dict[str, str]:
    return _rules(HOME.read_text(encoding="utf-8"), PHONE)


def _has(decls: str, prop: str, value: str) -> bool:
    return re.search(rf"(^|;)\s*{re.escape(prop)}:\s*{re.escape(value)}\s*(;|$)", decls) is not None


def test_on_a_phone_the_strip_is_a_two_column_grid():
    strip = _phone().get(".hs-id", "")
    assert _has(strip, "display", "grid"), strip
    assert _has(strip, "grid-template-columns", "repeat(2, minmax(0, 1fr))"), strip
    assert _has(strip, "gap", "6px"), strip  # the phone's chip gap, as before


def test_on_a_phone_the_strip_no_longer_swipes_and_sits_inside_the_gutters():
    rules = _phone()
    strip = rules.get(".hs-id", "")
    for gone in ("overflow-x", "scroll-snap-type", "scrollbar-width", "scroll-padding-inline"):
        assert not re.search(rf"(^|;)\s*{gone}:", strip), (gone, strip)
    assert "nowrap" not in strip, strip
    assert "* -1" not in strip, strip  # no negative gutter pull
    assert not re.search(r"(^|;)\s*padding:", strip), strip
    assert ".hs-id::-webkit-scrollbar" not in rules
    assert "scroll-snap-align" not in rules.get(".hs-id > *", "")


def test_on_a_phone_each_cell_may_shrink_and_its_words_wrap():
    rules = _phone()
    assert _has(rules.get(".hs-id > *", ""), "min-width", "0")
    assert _has(rules.get(".hs-id__value", ""), "white-space", "normal")
    assert _has(rules.get(".hs-id__label", ""), "white-space", "normal")
    for cell in (".hs-id__style", ".hs-id__chip"):
        assert _has(rules.get(cell, ""), "min-height", "44px"), cell


def test_on_a_phone_the_strip_keeps_its_place_above_the_left_out_line():
    """1455's left-out line shares the strip's order and follows it in the page."""
    css = HOME.read_text(encoding="utf-8")
    assert re.search(r"\.hs-id \{ order: 3;", css)
    assert re.search(r"\.hs-id-note \{ order: 3;", css)


def test_from_600_px_up_the_strip_is_as_on_main():
    css = HOME.read_text(encoding="utf-8")
    top = _rules(css, None)
    assert top[".hs-id"].strip(";").strip() == (
        "display: flex; flex-wrap: wrap; align-items: stretch; gap: 8px; "
        "margin: var(--space-3) 0 var(--space-1);"
    )
    assert _has(top[".hs-id__value"], "white-space", "nowrap")
    assert _has(top[".hs-id__label"], "white-space", "nowrap")
    wide = _rules(css, r"@media \(min-width: 1024px\)")
    assert _has(wide[".hs-id"], "flex-wrap", "nowrap")
