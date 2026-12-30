"""TICKET-1507: on a phone, Account kept the "{name} · signed in as {login id}" line.

Gate (comment 19485):
1. /account renders "{name} · signed in as {login id}" under "Your account" at every width:
   the element isn't hidden by any media query, asserted on the rendered page and the CSS.
2. Nothing else on Account changes (1402 and 1403 stay passed): their own test files.
3. No new words: the line's words are 1402's, read here from the trader's own record.

The words are checked against the trader's row in the database, not against the template.
The stylesheets are the ones the rendered page itself links to, so a sheet added later is read
too. Every login is made up (the worlds records).
"""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds

STATIC = Path("services/production/api/static")
HIDES = re.compile(r"\bdisplay\s*:\s*none\b|\bvisibility\s*:\s*(hidden|collapse)\b")


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _trader(engine, login_id: str) -> m.Trader:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()


def _account(client) -> str:
    page = client.get("/account")
    assert page.status_code == 200
    return page.text


def _header(page: str) -> str:
    found = re.search(r'<header class="ax-title">.*?</header>', page, flags=re.S)
    assert found, "the page has the ax-title header"
    return found.group(0)


def _line(header: str) -> re.Match:
    """The <p> straight after the title's <h1>: its tag, its attributes, its words."""
    found = re.search(r"</h1>\s*<p(?P<attrs>[^>]*)>(?P<words>.*?)</p>", header, flags=re.S)
    assert found, "a <p> follows the title"
    return found


def _classes(attrs: str) -> set[str]:
    found = re.search(r'class="([^"]*)"', attrs)
    return set(found.group(1).split()) if found else set()


def _stylesheets(page: str) -> dict[str, str]:
    sheets = {}
    for href in re.findall(r'<link rel="stylesheet" href="/static/([^"?]+)', page):
        sheets[href] = (STATIC / href).read_text(encoding="utf-8")
    assert "css/pages/account.css" in sheets, sorted(sheets)
    return sheets


def _rules(css: str, media: str = "") -> list[tuple[str, str, str]]:
    """(media condition, selector, body) for every rule, at-rule blocks opened by depth."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found, at = [], 0
    while True:
        opening = css.find("{", at)
        if opening < 0:
            return found
        head = css[at:opening].strip()
        depth, end = 1, opening + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[end], 0)
            end += 1
        inner = css[opening + 1 : end - 1]
        if head.startswith("@media"):
            found += _rules(inner, head)
        elif not head.startswith("@"):
            found += [(media, part.strip(), inner) for part in head.split(",")]
        at = end


COMPOUND = re.compile(r"^(?P<tag>[a-z][a-z0-9]*|\*)?(?P<rest>(?:[.#:\[][^.#:\[]*)*)$")


def _could_match(compound: str, tags: set[str], classes: set[str]) -> bool:
    """Whether a compound selector could select an element with one of tags and classes among
    these. Leans to yes on pseudo-classes, since a wrong yes only makes this test stricter."""
    parts = COMPOUND.match(compound)
    if not parts:
        return True
    if parts["tag"] not in (None, "*") and parts["tag"] not in tags:
        return False
    rest = parts["rest"]
    if "::" in rest or "#" in rest or "[" in rest:
        return False  # a pseudo-element, an id or an attribute the line doesn't have
    wanted = set(re.findall(r"\.([\w-]+)", re.sub(r":[\w-]+\([^)]*\)", "", rest)))
    return wanted <= classes


def _selects_the_line(selector: str, line: set[str], around: set[str], tags: set[str]) -> bool:
    compounds = [c for c in re.split(r"\s*[>+~]\s*|\s+", selector.strip()) if c]
    if not compounds or not _could_match(compounds[-1], {"p"}, line):
        return False
    return all(_could_match(c, tags, around) for c in compounds[:-1])


def _what_hides_the_line(page: str) -> list[str]:
    """Every rule in the page's own stylesheets that could hide the line, at any width."""
    line = _classes(_line(_header(page))["attrs"])
    around = {"ax-title", "title"}
    for _tag, attrs in re.findall(r"<(html|body|main|div|header)\b([^>]*)>", page):
        around |= _classes(attrs)
    tags = {"html", "body", "main", "div", "header", "h1"}
    return [
        f"{name}: {media or '(every width)'} {selector} {{{body.strip()}}}"
        for name, css in _stylesheets(page).items()
        for media, selector, body in _rules(css)
        if HIDES.search(body) and _selects_the_line(selector, line, around, tags)
    ]


# ---------- gate 1: the line under the title, at every width ----------


def test_the_line_says_who_is_signed_in_straight_under_the_title(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    trader = _trader(engine, worlds.LOGIN_ID)
    header = _header(_account(client))
    assert re.search(r'<h1 class="title">\s*Your account\s*</h1>', header)
    line = _line(header)
    assert _text(line["words"]) == f"{trader.display_name} · signed in as {trader.login_id}"
    assert "hidden" not in line["attrs"] and "style=" not in line["attrs"]


def test_no_stylesheet_hides_the_line_at_any_width(engine):
    """The rendered page's stylesheets, every rule and every @media block in them."""
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    assert _what_hides_the_line(_account(client)) == []


def test_account_css_hides_nothing_in_the_title_below_any_width():
    """The cause on main: `@media (max-width: 599px) { .ax-title > p.body { display: none; } }`."""
    css = (STATIC / "css/pages/account.css").read_text(encoding="utf-8")
    hidden = [
        (media, selector)
        for media, selector, body in _rules(css)
        if media and ".ax-title" in selector and HIDES.search(body)
    ]
    assert hidden == []


def test_the_finder_does_see_a_rule_that_hides_the_line():
    """The check above would catch the rule main had, and leaves a pseudo-element alone."""
    css = "@media (max-width: 599px) { .ax-title > p.body { display: none; } }"
    css += " .ax-title p::after { display: none; } [hidden] { display: none; }"
    found = [
        selector
        for _, selector, body in _rules(css)
        if HIDES.search(body)
        and _selects_the_line(selector, {"body", "ax-faint"}, {"ax-title"}, {"header"})
    ]
    assert found == [".ax-title > p.body"]


# ---------- negative space: whose name the line says ----------


def test_the_line_names_only_the_trader_signed_in(engine):
    client = worlds.client_of(worlds.TWO_TRADERS, engine)
    other = _trader(engine, "other")
    words = _text(_line(_header(_account(client)))["words"])
    assert words.endswith(f"signed in as {worlds.LOGIN_ID}")
    assert other.login_id not in words.split("signed in as ")[1]
