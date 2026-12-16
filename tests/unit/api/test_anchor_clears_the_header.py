"""A link to a line on a page lands with the line below the header bar [TICKET-1206].

UAT on 1150 gate 3: the losing-run page's Journal link (...#the-moment) opened with
the line under the sticky top bar. The browser scrolls an anchor to the top of the window;
app.css gives every anchor target (:target) a scroll-margin-top, so the line stops below
the bar. A unit test can't see layout (the browser check is in the PR); this holds the
rule and its size: the margin is at least the header's height, the header's height is the
token, and pages with the report's rail under the header leave room for both.
"""

from __future__ import annotations

import re
from pathlib import Path

CSS = Path("services/production/api/static/css")
DESKTOP = "@media (min-width: 1024px)"


def _plain(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def tokens() -> dict[str, str]:
    text = _plain((CSS / "tokens.css").read_text(encoding="utf-8"))
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", text))


def px(value: str, known: dict[str, str]) -> float:
    """A length in px: a number, a var() of a token, or a calc() sum of those."""
    value = value.strip()
    inner = re.fullmatch(r"calc\((.*)\)", value)
    if inner:
        parts = re.split(r"\s+([+-])\s+", inner.group(1).strip())
        total = px(parts[0], known)
        for sign, term in zip(parts[1::2], parts[2::2], strict=True):
            total += px(term, known) * (-1 if sign == "-" else 1)
        return total
    var = re.fullmatch(r"var\((--[\w-]+)\)", value)
    if var:
        return px(known[var.group(1)], known)
    number = re.fullmatch(r"(\d+(?:\.\d+)?)px", value)
    assert number, f"not a length in px: {value!r}"
    return float(number.group(1))


def blocks(text: str) -> tuple[str, str]:
    """app.css split into the rules outside the desktop query and those inside it."""
    outside, inside, rest = [], [], _plain(text)
    while DESKTOP in rest:
        at = rest.index(DESKTOP)
        outside.append(rest[:at])
        start = rest.index("{", at) + 1
        depth, i = 1, start
        while depth:
            depth += {"{": 1, "}": -1}.get(rest[i], 0)
            i += 1
        inside.append(rest[start : i - 1])
        rest = rest[i:]
    outside.append(rest)
    return "\n".join(outside), "\n".join(inside)


def margin_for(rules: str, selector: str) -> str | None:
    """The scroll-margin-top a rule for exactly this selector sets, if any."""
    for selectors, body in re.findall(r"([^{}]+)\{([^}]*)\}", rules):
        if selector in (s.strip() for s in selectors.split(",")):
            found = re.search(r"scroll-margin-top:\s*([^;]+)", body)
            if found:
                return found.group(1)
    return None


APP = (CSS / "app.css").read_text(encoding="utf-8")
PHONE, WIDE = blocks(APP)
TOKENS = tokens()


def token(name: str) -> float:
    return px(f"var({name})", TOKENS)


HEADER = "--bottom-nav-height"  # on desktop the bottom nav is the header bar (845)
RAIL = ".screen:has(.rail) :target"


def test_the_desktop_header_is_the_token_tall():
    """The bar the line hid under: its height is the token the margin is measured against."""
    nav = re.search(r"(?:^|\n)\s*\.bottom-nav\s*\{([^}]*)\}", WIDE)
    assert nav, "no desktop rule for .bottom-nav"
    assert f"height: var({HEADER})" in nav.group(1)


def test_an_anchor_target_clears_the_header_on_desktop():
    margin = margin_for(WIDE, ":target")
    assert margin, "no scroll-margin-top for :target on desktop"
    assert px(margin, TOKENS) >= token(HEADER), (margin, token(HEADER))


def test_an_anchor_target_has_a_margin_on_a_phone_too():
    """No bar on top of a Journal on a phone; the line still stops a little below the edge."""
    margin = margin_for(PHONE, ":target")
    assert margin and px(margin, TOKENS) > 0, margin


def test_on_a_report_page_the_target_clears_the_rail_and_the_header():
    """A fact page's rail sticks under the header (its path is at least --path-bar-height),
    so a link within the page (#run-longest, #when, ...) needs room for both."""
    phone, wide = margin_for(PHONE, RAIL), margin_for(WIDE, RAIL)
    assert phone and px(phone, TOKENS) >= token("--path-bar-height"), phone
    assert wide and px(wide, TOKENS) >= token("--path-bar-height") + token(HEADER), wide


def test_the_kits_stylesheet_carries_no_such_rule():
    """components.css stays the kit's: the rule is app.css's."""
    assert "scroll-margin" not in (CSS / "components.css").read_text(encoding="utf-8")


def test_the_desktop_margin_comes_after_the_phone_one():
    """Same selector, same weight: the later rule wins, so the phone's margin must come first
    or it would undo the desktop's."""
    plain = _plain(APP)
    phone_at = plain.index(":target { scroll-margin-top")
    desktop_at = plain.index(":target", plain.index(DESKTOP, phone_at))
    assert phone_at < desktop_at
    assert margin_for(PHONE, ":target") == "var(--space-6)"
