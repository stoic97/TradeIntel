"""TICKET-1423: When you trade draws every day choice at the grid's own size.

The grid's SVG was stretched to the column's width (CSS ``width: 100%``, up to 420 px) from a
viewBox as wide as its hour columns. All days on a record with many hours came out near 1:1;
Expiry day with one hour column (a viewBox 58 wide) came out seven times over, the 10 px
weekday labels near 80 px; and with no trade opened on an expiry day (a viewBox 34 wide, the
labels alone) the labels filled the screen with no cell at all.

Now the SVG carries its own width and height, the CSS only lets it shrink to fit (never grow),
and a choice with no trade in it draws no grid, one line instead.

Every trade here is made up; the expected values are worked by hand in the comments.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from services.production.api import numbers as N
from services.production.api.app import TEMPLATES
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
CSS = Path(__file__).resolve().parents[3] / "services/production/api/static/css/app.css"


def trip(tid: str, opened: str, net: str) -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    line = mx.TradeLine(
        "NIFTY",
        "OPT",
        "Buy",
        1,
        None,
        None,
        D(net),
        strike=D("24000"),
        option_type="CE",
        entry_ts=entry,
    )
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=entry + timedelta(minutes=15),
        holding_seconds=900,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


# Made up, all NIFTY options expiring Tue 3 Feb 2026:
#   Mon 2 Feb 09:10 a +100, 10:20 b -40, 14:05 c +60   -> Other days (the day before expiry)
#   Tue 3 Feb 09:20 x +300, 09:50 y -100               -> Expiry day: one column, 9; +200
RECORD = [
    trip("a", "2026-02-02T09:10", "100"),
    trip("b", "2026-02-02T10:20", "-40"),
    trip("c", "2026-02-02T14:05", "60"),
    trip("x", "2026-02-03T09:20", "300"),
    trip("y", "2026-02-03T09:50", "-100"),
]
EXPIRIES = {loader.expiry_key(t.lines[0]): date(2026, 2, 3) for t in RECORD}
MONDAY_ONLY = [t for t in RECORD if t.trip_id in ("a", "b", "c")]


def drawn(trips, days: str) -> str:
    return TEMPLATES.env.get_template("_when.html").render(when=N.when(trips, EXPIRIES, days=days))


def grids(html: str) -> list[dict[str, str]]:
    found = []
    for tag in re.findall(r'<svg class="when__grid"[^>]*>', html):
        found.append(dict(re.findall(r'(\w[\w-]*)="([^"]*)"', tag)))
    return found


def _rule(selector: str) -> str:
    found = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS.read_text(encoding="utf-8"))
    assert found, f"no {selector} rule in app.css"
    return found.group(1)


# ---------- 1. every choice draws at the grid's own size ----------


def test_one_hour_column_is_drawn_at_its_own_size():
    # Expiry day: one column. Width 34 (labels) + 24 (one hour) = 58; height 14 + 22 x 5 = 124.
    [svg] = grids(drawn(RECORD, "expiry"))
    assert svg["viewBox"] == "0 0 58 124"
    assert (svg.get("width"), svg.get("height")) == ("58", "124")


def test_every_choice_carries_its_viewbox_size():
    for days in ("all", "expiry", "other"):
        for svg in grids(drawn(RECORD, days)):
            _, _, w, h = svg["viewBox"].split()
            assert (svg.get("width"), svg.get("height")) == (w, h), days


def test_the_css_never_stretches_the_grid():
    rule = _rule(".when__grid")
    assert not re.search(r"(?<![-\w])width\s*:\s*100%", rule), rule
    assert re.search(r"max-width\s*:\s*100%", rule), rule
    assert re.search(r"height\s*:\s*auto", rule), rule


# ---------- 1. a choice with no trade in it draws no grid ----------


def test_no_trade_on_an_expiry_day_draws_no_grid_and_says_so():
    html = drawn(MONDAY_ONLY, "expiry")
    assert grids(html) == []
    assert "You opened no trades on an expiry day." in re.sub(r"<[^>]+>", "", html)
    assert "Every hour as numbers" not in html


def test_no_trade_on_other_days_says_so():
    # Only Tuesday's two, opened on their own expiry: Other days is empty.
    html = drawn([t for t in RECORD if t.trip_id in ("x", "y")], "other")
    assert grids(html) == []
    assert "You opened no trades on other days." in re.sub(r"<[^>]+>", "", html)


def test_a_choice_with_trades_says_no_empty_line():
    html = drawn(RECORD, "expiry")
    assert "You opened no" not in html
    assert "Every hour as numbers" in html


# ---------- 3. figures and links unchanged ----------


def test_the_one_column_cell_keeps_its_figure_and_link():
    view = N.when(RECORD, EXPIRIES, days="expiry")
    [block] = view["blocks"]
    tuesday = next(r for r in block["rows"] if r["weekday"] == "Tuesday")
    [c] = tuesday["cells"]
    # x +300 and y -100, both opened at 09: 2 trades, +200.
    assert (c["hour"], c["trades"], c["net"]) == (9, 2, D(200))
    assert parse_qs(urlparse(c["href"]).query) == {
        "opened": ["tuesday"],
        "hour": ["9"],
        "days": ["expiry"],
    }


def test_an_empty_choice_has_no_blocks():
    assert N.when(MONDAY_ONLY, EXPIRIES, days="expiry")["blocks"] == []


# ---------- through the route ----------


def test_numbers_page_grids_carry_their_size(engine):
    client = worlds.client_of(worlds.demo(), engine)
    for days in ("all", "expiry", "other"):
        html = client.get(f"/numbers?days={days}").text
        section = re.search(r'<section class="when" id="when">.*?</section>', html, re.DOTALL)
        assert section, days
        drawn_grids = grids(section.group(0))
        for svg in drawn_grids:
            _, _, w, h = svg["viewBox"].split()
            assert (svg.get("width"), svg.get("height")) == (w, h), days
        # Either a grid with at least one hour column, or the one line, never labels alone.
        if not drawn_grids:
            assert "You opened no trades on" in section.group(0), days
        for svg in drawn_grids:
            assert int(svg["viewBox"].split()[2]) > N.LABEL_W, days
