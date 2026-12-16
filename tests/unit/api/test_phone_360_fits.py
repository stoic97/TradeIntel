"""TICKET-1178: /numbers and the fact pages fit a 360 px phone.

Found in the train-3 smoke pass on a vivo Y20 (360 px, Chrome): both pages scrolled sideways.
Measured locally in headless Chromium at 360 and 320 px on the demo record with a capital:

- /numbers: the four- and five-column tables (``.numbers__table``) are as wide as their
  one-line cells (every ``.table td`` is nowrap), 367 px for the days table, so the page was
  383 px wide.
- /mirror/fact/worst-days: in the report's rail the path bar (``.rail .path``, a flex item
  with ``min-width: auto``) could not shrink below its one-line crumbs, 450 px, so the page was
  466 px wide. With that fixed, one more at 320 px: an open day's trade rows (the kit's fixed
  columns) left the result 20 px and it spilled, 330 px.
- Also fixed, same class (a sweep of every /mirror/fact/<key> page at 360 and 320 px):
  /mirror/fact/hidden's per-book tables (``table.table[data-table=hidden]``, 414 px, page 434 at
  both widths); at 320 px the clock's hour tables (``.clock-book__table``), the wins-gap figures
  table on the math page (``.wg-figures .ch-table``, once opened), and the trade lists on money,
  run and busiest (the kit's fixed trade columns, as on an open worst day).

Pinned here, on both pages as rendered: no element carries a fixed width or minimum width over
320 px (a ``width``/``min-width`` in px in a style attribute, or a ``width`` attribute such as an
SVG's) unless it sits in a labelled box that scrolls on its own (``overflow-x: auto``); every
table sits in such a box, so a table that must stay wide scrolls inside it and never the page;
the stylesheets set no width over 320 px on a class these pages use without ``max-width: 100%``;
and the rail's path may shrink, its crumbs wrapping to a second line. Whether it fits is a
browser fact: measured at 360 and 320 px before and after, on the PR.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from tests.helpers.upload import CSRF, sign_up

PHONE = 320  # the narrowest common phone: nothing fixed may be wider than this
PAGES = ("/numbers", "/mirror/fact/worst-days", "/mirror/fact/hidden")
# Fact pages whose overflow was a table or a trade list: that table or list scrolls in its box.
TABLES_THAT_OVERFLOWED = {
    "/mirror/fact/clock": "clock-book__table",
    "/mirror/fact/math": "ch-table",
}
TRADE_LISTS = ("/mirror/fact/money", "/mirror/fact/run", "/mirror/fact/busiest")
CSS_DIR = Path("services/production/api/static/css")


def _css(name: str) -> str:
    return re.sub(r"/\*.*?\*/", "", (CSS_DIR / name).read_text(encoding="utf-8"), flags=re.DOTALL)


APP_CSS = _css("app.css")
CSS = _css("components.css") + "\n" + APP_CSS
BLOCKS = re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)


def rule(selector: str, css: str = APP_CSS) -> str:
    """Every declaration block whose selector list names ``selector``, joined."""
    return " ".join(
        body
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if selector in [x.strip() for x in sel.split(",")]
    )


# A class whose own rule makes it scroll sideways by itself.
SCROLLERS = {
    sel.strip()[1:]
    for sel, body in BLOCKS
    if re.fullmatch(r"\s*\.[\w-]+\s*", sel) and re.search(r"overflow-x:\s*auto", body)
}

VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}
STYLE_WIDTH = re.compile(r"(?<![\w-])(min-width|width)\s*:\s*(\d+(?:\.\d+)?)px")
ATTR_WIDTH = re.compile(r"(\d+(?:\.\d+)?)(px)?")


class _Walk(HTMLParser):
    """Each element's fixed widths over PHONE, and each table, with whether it is in a box."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []  # (tag, is a labelled scroll box)
        self.too_wide: list[str] = []
        self.loose_tables: list[str] = []
        self.loose_trade_lists: list[str] = []

    def _boxed(self) -> bool:
        return any(box for _, box in self.stack)

    def _look(self, tag: str, attrs: dict[str, str | None]) -> bool:
        classes = set((attrs.get("class") or "").split())
        labelled = bool(attrs.get("aria-label") or attrs.get("aria-labelledby"))
        box = bool(classes & SCROLLERS) and labelled
        where = f"<{tag} class={attrs.get('class')!r}>"
        if not self._boxed():
            for prop, px in STYLE_WIDTH.findall(attrs.get("style") or ""):
                if float(px) > PHONE:
                    self.too_wide.append(f"{where} style {prop}: {px}px")
            m = ATTR_WIDTH.fullmatch((attrs.get("width") or "").strip())
            if m and float(m.group(1)) > PHONE:
                self.too_wide.append(f'{where} width="{attrs["width"]}"')
            if tag == "table":
                self.loose_tables.append(where)
            if tag == "div" and classes & {"trades", "ranked-lists"}:
                self.loose_trade_lists.append(where)
        return box

    def handle_starttag(self, tag, attrs):
        box = self._look(tag, dict(attrs))
        if tag not in VOID:
            self.stack.append((tag, box))

    def handle_startendtag(self, tag, attrs):
        self._look(tag, dict(attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


def walk(html: str) -> _Walk:
    w = _Walk()
    w.feed(html)
    w.close()
    return w


@pytest.fixture()
def rendered(engine) -> dict[str, str]:
    client = sign_up(TestClient(create_app()), engine, "N-1178", "phone360")
    client.post(
        "/upload/demo", data={"csrf_token": CSRF.search(client.get("/upload").text).group(1)}
    )
    client.post(
        "/budget",
        data={
            "csrf_token": CSRF.search(client.get("/budget").text).group(1),
            "value": "2",
            "unit": "PCT",
            "capital_amount": "200000",
            "effective_from": "2025-01-01",
        },
    )
    out = {}
    for path in PAGES + tuple(TABLES_THAT_OVERFLOWED) + TRADE_LISTS:
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code)
        out[path] = r.text
    return out


def test_the_record_draws_what_overflowed(rendered):
    assert rendered["/numbers"].count('class="table numbers__table"') >= 5
    assert 'class="rail"' in rendered["/mirror/fact/worst-days"]
    assert 'class="day-block"' in rendered["/mirror/fact/worst-days"]
    assert 'class="chart' in rendered["/mirror/fact/worst-days"]
    assert rendered["/mirror/fact/hidden"].count('data-table="hidden"') >= 2
    for path, cls in TABLES_THAT_OVERFLOWED.items():
        assert f'class="table {cls}"' in rendered[path], path
    for path in TRADE_LISTS:
        assert '<div class="trades' in rendered[path] or 'class="ranked-lists"' in rendered[path], (
            path
        )


@pytest.mark.parametrize("path", PAGES)
def test_nothing_fixed_is_wider_than_a_phone_outside_its_own_scroll_box(rendered, path):
    assert walk(rendered[path]).too_wide == []


@pytest.mark.parametrize("path", PAGES)
def test_every_table_scrolls_inside_its_own_labelled_box(rendered, path):
    assert walk(rendered[path]).loose_tables == []


@pytest.mark.parametrize("path", TABLES_THAT_OVERFLOWED)
def test_a_fact_pages_table_that_overflowed_scrolls_inside_its_own_labelled_box(rendered, path):
    cls = TABLES_THAT_OVERFLOWED[path]
    assert [t for t in walk(rendered[path]).loose_tables if cls in t] == []


@pytest.mark.parametrize("path", TRADE_LISTS)
def test_a_fact_pages_trade_list_scrolls_inside_its_own_labelled_box_under_360(rendered, path):
    assert walk(rendered[path]).loose_trade_lists == []


def test_the_scroll_box_scrolls_sideways_and_stays_inside_the_page():
    assert "table-scroll" in SCROLLERS
    assert "max-width: 100%" in rule(".table-scroll")


def test_no_rule_on_these_pages_sets_a_width_over_a_phone_without_max_width(rendered):
    used = {
        c
        for path, html in rendered.items()
        if path in PAGES
        for attr in re.findall(r'class="([^"]*)"', html)
        for c in attr.split()
    }
    bad = []
    for sel, body in BLOCKS:
        named = set(re.findall(r"\.([\w-]+)", sel))
        if not named & used:
            continue
        wide = [px for _, px in STYLE_WIDTH.findall(body) if float(px) > PHONE]
        if wide and not re.search(r"max-width:\s*100%", body):
            bad.append(f"{sel.strip()} {{{body.strip()}}}")
    assert bad == []


def test_the_rails_path_shrinks_and_its_crumbs_wrap():
    assert "min-width: 0" in rule(".rail .path")
    assert "flex-wrap: wrap" in rule(".rail .path__crumbs")


def test_an_open_worst_day_scrolls_its_trades_inside_their_own_box_under_360(rendered):
    """At 320 px an open day's trade rows (the kit's fixed columns, 260 px before the result)
    left the result 20 px and it spilled 30 px past the page. Under 360 px the trades scroll in
    a box labelled by their day; at 360 and over they fit, and keep their sticky heading."""
    page = rendered["/mirror/fact/worst-days"]
    blocks = re.findall(
        r'<details class="day-block" id="day-([\d-]+)">(.*?)</details>', page, re.DOTALL
    )
    assert blocks
    for iso, block in blocks:
        assert f'<span class="day-block__when" id="day-{iso}-when">' in block
        assert (
            f'<div class="trades-scroll" role="region" aria-labelledby="day-{iso}-when"><div class="trades'
            in block
        )
    narrow = APP_CSS[APP_CSS.index("@media (max-width: 359px) {") :]
    narrow = narrow[: narrow.index("\n}")]
    assert re.search(r"\.trades-scroll \{[^}]*overflow-x: auto", narrow)


def test_a_numbers_table_row_name_wraps_instead_of_widening_the_table():
    assert "white-space: normal" in rule(".numbers__table td:first-child")


def test_components_css_is_the_kits():
    kit = Path("docs/design/scope-kit/static/css/components.css").read_bytes()
    assert (CSS_DIR / "components.css").read_bytes() == kit
