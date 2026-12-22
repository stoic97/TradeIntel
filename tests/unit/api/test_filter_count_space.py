"""TICKET-1378: each book in the report filter reads "{book} · {n} trades", one book a line.

On a phone the Book row read "NIFTY options· 753 trades": the template writes the space, but
the phone's choice was an inline-flex box, and a flex box drops the space between the book's
name and its count. These tests read each choice's own text the way a browser's textContent
does (tags removed, nothing added in their place), so a lost space can't be hidden by the tag
around the count, and read the stylesheets for the phone's layout of the Book row.

The file is synthetic and each count is worked by hand from its rows:

    2025-01-07  NIFTY      bought, sold      one NIFTY trade
    2025-02-04  NIFTY      bought, sold      one NIFTY trade
    2025-11-03  WIDGETOIL  bought, sold      one WIDGETOIL trade

    All books 3 · NIFTY options 2 · WIDGETOIL options 1

The words are those signed on 1291's gate: "{book} · {n} trades", and "1 trade" for one.
"""

from __future__ import annotations

import html
import re
from decimal import Decimal
from pathlib import Path

from tests.helpers.read_again import HEADER, send

REPO = Path(__file__).resolve().parents[3]
CSS = REPO / "services/production/api/static/css"


def _nifty(day: str, time: str, side: str, value: int) -> str:
    return (
        f"{day},{time},NIFTY 27 FEB 20000 CALL,{side},INTRADAY,NSE,Derivative,75,"
        f"{value / 75:.2f},{value:.2f},Traded"
    )


def _widget(day: str, time: str, side: str, price: str) -> str:
    return (
        f"{day},{time},WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{Decimal(price) * 100:.2f},Traded"
    )


FILE = (
    "\n".join(
        [
            HEADER,
            _nifty("2025-01-07", "09:30:00", "BUY", 7500),
            _nifty("2025-01-07", "09:40:00", "SELL", 7800),
            _nifty("2025-02-04", "10:00:00", "BUY", 6000),
            _nifty("2025-02-04", "10:20:00", "SELL", 5700),
            _widget("2025-11-03", "11:00:00", "BUY", "10.00"),
            _widget("2025-11-03", "11:30:00", "SELL", "12.00"),
        ]
    ).encode()
    + b"\n"
)

# Hand-worked from the rows above (module docstring).
EXPECTED = ["All books · 3 trades", "NIFTY options · 2 trades", "WIDGETOIL options · 1 trade"]

CHOICE = re.compile(r'<a class="report-filter__choice"[^>]*>(.*?)</a>', re.S)


def text_of(fragment: str) -> str:
    """An element's text as a browser's textContent gives it: tags removed with nothing put in
    their place, then white space collapsed as the page shows it."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def book_choices(block: str) -> list[str]:
    """The text of each choice in a block's Book row."""
    row = block.split("Book</span>", 1)[1].split("</p>", 1)[0]
    return [text_of(c) for c in CHOICE.findall(row)]


def phone_and_desk(page: str) -> dict[str, str]:
    phone = page.split('<details class="report-filter__phone">', 1)[1].split("</details>", 1)[0]
    desk = page.split('<div class="report-filter__desk">', 1)[1].split("</div>", 1)[0]
    return {"phone": phone, "desk": desk}


# ---------- gate 1: "{book} · {n} trades", a space each side of the dot ----------


def test_each_book_choice_reads_book_dot_count_with_spaces(client):
    send(client, FILE)
    page = client.get("/mirror").text
    for where, block in phone_and_desk(page).items():
        assert book_choices(block) == EXPECTED, where


def test_the_count_starts_after_a_space_inside_the_choice(client):
    """The text node before the count ends in a space, so the space belongs to the name's
    words and not to the count's own box."""
    send(client, FILE)
    page = client.get("/mirror").text
    for where, block in phone_and_desk(page).items():
        row = block.split("Book</span>", 1)[1].split("</p>", 1)[0]
        for choice in CHOICE.findall(row):
            name, count = choice.split('<span class="report-filter__count">', 1)
            assert name.endswith(" ") and not name.endswith("  "), (where, name)
            assert text_of(count).startswith("· "), (where, count)


# ---------- the stylesheets: no box that drops the space, one book a line on a phone ----------


def rules() -> list[tuple[str, dict[str, str]]]:
    """Every (selector, declarations) in app.css and the page stylesheets, in link order."""
    found = []
    for path in [CSS / "app.css", *sorted((CSS / "pages").glob("*.css"))]:
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            decls = {}
            for decl in body.split(";"):
                if ":" in decl:
                    key, value = decl.split(":", 1)
                    decls[key.strip()] = value.strip()
            for selector in selectors.split(","):
                found.append((" ".join(selector.split()), decls))
    return found


FLEX_OR_GRID = re.compile(r"^(inline-)?(flex|grid)\b")


def test_no_rule_makes_a_choice_a_flex_or_grid_box():
    """A flex or grid box drops the white space between its children, which is how the space
    before the dot went."""
    for selector, decls in rules():
        if selector.split(" ")[-1].startswith(".report-filter__choice"):
            assert not FLEX_OR_GRID.match(decls.get("display", "")), (selector, decls)


def test_on_a_phone_each_book_takes_its_own_line():
    """Each choice that carries a count takes the phone row's whole width, so no two books share
    a line; the Period choices, with no count, still wrap side by side."""
    whole = [
        selector
        for selector, decls in rules()
        if selector.startswith(".report-filter__phone")
        and ".report-filter__choice:has(.report-filter__count)" in selector
        and (decls.get("flex") == "0 0 100%" or decls.get("flex-basis") == "100%")
    ]
    assert whole, "no phone rule puts each book on its own line"


def test_the_phone_choice_keeps_a_thumbs_width():
    tall = [
        decls
        for selector, decls in rules()
        if selector == ".report-filter__phone .report-filter__choice"
        and decls.get("min-height") == "var(--tap-min)"
    ]
    assert tall
