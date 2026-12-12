"""TICKET-1170: on the reveal's navy page, every word of the Period and Book filter can be read.

Raised by the founder's review of 5 Dec: the layout draws the report's filter on every page that
has one, the reveal included, but its rules were for the white page: blue choices, the chosen
one in ink. On navy the chosen "All" and "All books" were ink on navy (1:1) and the other
choices dark blue on navy (1.79:1); the labels were 3.38:1. With a filter chosen, the words
under it were white on their pale box (1.06:1).

Built: gate line 1, the filter stays on the reveal and reads on navy. The reveal's figures
follow the filter, so the line that says what they are filtered to stays with them. Pinned
here: the reveal for a record with two years and two books draws the filter on its navy screen,
and every part of the filter resolves, on navy, to a colour at least 4.5:1 against the navy.
Measured in headless Chromium at 1280, 1440 and 390 px, before and after, on the PR.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from tests.helpers.contracts import expiry_text
from tests.helpers.read_again import HEADER, send, words

CSS_DIR = Path("services/production/api/static/css")
TOKENS = dict(
    re.findall(r"(--[\w-]+):\s*([^;]+);", (CSS_DIR / "tokens.css").read_text(encoding="utf-8"))
)


def _nifty(day: str, side: str, value: int, units: int) -> str:
    # An expiry only the day's own lot entry covers (TICKET-966): "30 JAN" 2025 is covered by two
    # entries, and a Dhan row names no cycle to tell weekly from monthly.
    expiry = expiry_text("NSE", "NIFTY", date.fromisoformat(day))
    return (
        f"{day},09:30:00,NIFTY {expiry} 20000 CALL,{side},INTRADAY,NSE,Derivative,{units},"
        f"{value / units:.2f},{value:.2f},Traded"
    )


def _widget(day: str, side: str, price: str) -> str:
    return (
        f"{day},11:00:00,WIDGETOIL 19 NOV 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price},"
        f"{Decimal(price) * 100:.2f},Traded"
    )


TWO_YEARS_TWO_BOOKS = (
    "\n".join(
        [
            HEADER,
            _nifty("2024-01-02", "BUY", 5000, 50),
            _nifty("2024-01-02", "SELL", 4500, 50),
            _nifty("2025-01-07", "BUY", 7500, 75),
            _nifty("2025-01-07", "SELL", 7800, 75),
            _widget("2025-11-03", "BUY", "10.00"),
            _widget("2025-11-03", "SELL", "12.00"),
        ]
    ).encode()
    + b"\n"
)


def served_css() -> str:
    """Every sheet the layout links, in its order, comments dropped."""
    names = [
        "components.css",
        "app.css",
        *sorted(p.relative_to(CSS_DIR).as_posix() for p in (CSS_DIR / "pages").glob("*.css")),
    ]
    text = "\n".join((CSS_DIR / n).read_text(encoding="utf-8") for n in names)
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def declared(selector: str, prop: str) -> str | None:
    """The last value any served rule naming exactly ``selector`` gives ``prop``."""
    value = None
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", served_css()):
        if selector in [s.strip() for s in sel.split(",")]:
            m = re.search(rf"(?<![\w-]){re.escape(prop)}\s*:\s*([^;]+)", body)
            if m:
                value = m.group(1).strip()
    return value


def hex_of(value: str) -> str:
    while m := re.fullmatch(r"var\((--[\w-]+)\)", value.strip()):
        value = TOKENS[m.group(1)].split("/*")[0].strip()
    assert re.fullmatch(r"#[0-9A-Fa-f]{6}", value), value
    return value


def contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


NAVY = "var(--color-navy)"
# Each part of the filter and the rule that colours it on a navy screen.
ON_NAVY = {
    "the Period and Book labels": ".on-navy .report-filter .label",
    "a choice": ".on-navy .report-filter__choice",
    "the chosen one": '.on-navy .report-filter__choice[aria-current="true"]',
    "the phone's folded line": ".on-navy .report-filter__summary",
    "the words under it": ".on-navy .report-filter__words",
}


def test_the_reveal_draws_the_filter_on_its_navy_screen_for_two_years_and_two_books(client):
    send(client, TWO_YEARS_TWO_BOOKS)
    r = client.get("/mirror/reveal", follow_redirects=False)
    assert r.status_code == 200, r.status_code
    assert 'class="screen screen--navy on-navy"' in r.text
    assert 'class="report-filter"' in r.text
    said = words(r.text)
    for label in ("Period All 2024 2025", "Book All books", "NIFTY options", "WIDGETOIL options"):
        assert label in said, label


def test_every_part_of_the_filter_reads_on_navy_at_4_5_to_1():
    low = {}
    for part, selector in ON_NAVY.items():
        colour = declared(selector, "color")
        ratio = contrast(hex_of(colour), hex_of(NAVY)) if colour else 0.0
        if ratio < 4.5:
            low[part] = (colour, round(ratio, 2))
    assert low == {}


def test_the_words_under_the_filter_sit_on_the_navy_not_a_pale_box():
    assert declared(".on-navy .report-filter__words", "background") == "transparent"


def test_on_navy_the_choices_are_white_not_blue():
    colour = declared(".on-navy .report-filter__choice", "color")
    assert colour is not None and hex_of(colour) == "#FFFFFF"
