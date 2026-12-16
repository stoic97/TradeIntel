"""TICKET-1171: on a laptop, the reveal's header shows the PlusEV Scope lockup in ink on its white bar.

Raised by the founder's review of 5 Dec: the desktop header on the reveal had Home, Scope,
Journal and Account and nothing on the left. The kit's ``.screen--navy .lockup`` (and
``.on-navy .lockup``) turn the lockup white on a navy screen, so it is white where it sits on
navy; but on a laptop the nav is a header bar on the page's white, and the lockup in it was
white on white (1:1, measured in headless Chromium at 1280 and 1440 px).

The lockup is ink on white, white on navy (handoff 7, D5). Pinned here, on the reveal as
rendered: the header's lockup sits in the nav bar, the bar's background is the page white,
and the colour the served stylesheets resolve for that lockup at desktop width is ink, at
least 4.5:1 on the bar; a lockup on the navy stage still resolves to white. Measured in the
browser before and after, on the PR.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.helpers.upload import CSRF

CSS_DIR = Path("services/production/api/static/css")
TOKENS = dict(
    re.findall(r"(--[\w-]+):\s*([^;/]+?)\s*;", (CSS_DIR / "tokens.css").read_text(encoding="utf-8"))
)
DESKTOP = 1440


def _media_applies(cond: str, width: int) -> bool:
    if not re.search(r"(min|max)-width", cond) or re.search(
        r"\b(print|hover|prefers|orientation)\b", cond
    ):
        return False
    lo = [int(x) for x in re.findall(r"min-width:\s*(\d+)px", cond)]
    hi = [int(x) for x in re.findall(r"max-width:\s*(\d+)px", cond)]
    return all(width >= x for x in lo) and all(width <= x for x in hi)


def rules_at(width: int) -> list[tuple[str, str]]:
    """Every served (selector, body), in order, with the @media blocks that apply at ``width``."""
    names = [
        "components.css",
        "app.css",
        *sorted(p.relative_to(CSS_DIR).as_posix() for p in (CSS_DIR / "pages").glob("*.css")),
    ]
    css = re.sub(
        r"/\*.*?\*/",
        "",
        "\n".join((CSS_DIR / n).read_text(encoding="utf-8") for n in names),
        flags=re.DOTALL,
    )
    out, i = [], 0
    while i < len(css):
        m = re.compile(r"\s*(@media[^{]*|[^{}@]+)\{").match(css, i)
        if not m:
            i = css.find("}", i) + 1 if css.find("}", i) >= 0 else len(css)
            continue
        head, start = m.group(1).strip(), m.end()
        if head.startswith("@media"):
            depth, j = 1, start
            while depth:
                depth += {"{": 1, "}": -1}.get(css[j], 0)
                j += 1
            if _media_applies(head, width):
                out.extend(re.findall(r"([^{}]+)\{([^{}]*)\}", css[start : j - 1]))
            i = j
        else:
            end = css.index("}", start)
            out.append((head, css[start:end]))
            i = end + 1
    return out


def _matches(selector: str, chain: list[set[str]]) -> int | None:
    """The selector's specificity if it matches the last element of ``chain`` (class sets, outermost
    first) through descendant combinators of class-only compounds; None otherwise."""
    parts = selector.split()
    if not parts or not all(re.fullmatch(r"(\.[\w-]+)+", p) for p in parts):
        return None
    need = [set(re.findall(r"\.([\w-]+)", p)) for p in parts]
    if not need[-1] <= chain[-1]:
        return None
    k = len(need) - 2
    for classes in reversed(chain[:-1]):
        if k >= 0 and need[k] <= classes:
            k -= 1
    return sum(len(n) for n in need) if k < 0 else None


def resolved(prop: str, chain: list[set[str]], width: int = DESKTOP) -> str | None:
    """The value of ``prop`` the cascade gives the last element of ``chain``, inherited if unset."""
    for depth in range(len(chain), 0, -1):
        best = None
        for order, (sels, body) in enumerate(rules_at(width)):
            m = re.search(rf"(?<![\w-]){re.escape(prop)}\s*:\s*([^;]+)", body)
            if not m:
                continue
            for sel in sels.split(","):
                spec = _matches(sel.strip(), chain[:depth])
                if spec is not None and (best is None or (spec, order) >= best[:2]):
                    best = (spec, order, m.group(1).strip())
        if best or prop != "color":
            return best[2] if best else None
    return None


def hex_of(value: str) -> str:
    while m := re.fullmatch(r"var\((--[\w-]+)\)", value.strip()):
        value = TOKENS[m.group(1)]
    return value.upper()


def contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.fixture()
def reveal(client) -> str:
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    r = client.get("/mirror/reveal", follow_redirects=False)
    assert r.status_code == 200, r.status_code
    return r.text


SCREEN = {"screen", "screen--navy", "on-navy"}
BAR = {"bottom-nav"}
HEADER_LOCKUP = [SCREEN, BAR, {"lockup-link", "bottom-nav__mark"}, {"lockup"}]


def test_the_reveals_header_lockup_sits_in_the_nav_bar_on_its_navy_screen(reveal):
    assert '<div class="screen screen--navy on-navy">' in reveal
    assert re.search(
        r'<nav class="bottom-nav" aria-label="Main"><a class="lockup-link bottom-nav__mark" '
        r'href="/"[^>]*><span class="lockup">',
        reveal,
    )


def test_the_header_bar_is_the_page_white_at_desktop_width():
    assert hex_of(resolved("background", [SCREEN, BAR])) == "#FFFFFF"


def test_the_header_lockup_resolves_to_ink_on_the_white_bar_at_desktop_width():
    colour = hex_of(resolved("color", HEADER_LOCKUP))
    assert colour == hex_of("var(--color-ink)")
    assert contrast(colour, "#FFFFFF") >= 4.5


def test_a_lockup_on_the_navy_itself_stays_white():
    assert hex_of(resolved("color", [SCREEN, {"lockup"}])) == "#FFFFFF"
    assert hex_of(resolved("color", [{"stage"}, {"lockup"}])) == "#FFFFFF"
