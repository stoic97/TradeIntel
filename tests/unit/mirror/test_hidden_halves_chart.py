"""TICKET-1229: "What your tradebook has been hiding" draws each book's two halves above its table.

Gate: a book with enough trades draws the rate it won at beside break-even on one rate scale, and
net per trade as two bars from one zero line; the table stays under the chart, one tap away, with
every row it has today; the chart's figures equal the table's; a book under the minimum draws no
chart; the chart draws through services/production/api/charts.py and carries its figures as a
text table.

The book is made up here: WIDGETOIL has 64 same-day trades on eight days, 32 in each half, the
first four days net positive per trade, the last four net negative. WIDGETIDX has five trades,
under the minimum. THIN has 40 trades: a book with enough trades whose halves are under the 30 a
rate needs.
No trader data is in this file.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser

from services.production.api import charts
from services.production.api import scope_facts as SF
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_facts import fact_page
from tests.unit.mirror.wording import page_text

IST = timezone(timedelta(hours=5, minutes=30))
FIRST_DAY = [100, 100, -40, 30, -20, -30, 60, -30]  # +170 on eight trades
SECOND_DAY = [-60, 20, -80, 10, -50, 40, -20, -10]  # -150 on eight trades
LABELS = ("You win", "Break even at", "Net per trade")


def _trip(i: int, day: str, net: int, symbol: str, minute: int) -> mx.Trip:
    entry = datetime.fromisoformat(day).replace(hour=10, minute=minute, tzinfo=IST)
    leave = entry + timedelta(minutes=5)
    return mx.Trip(
        f"T{i}",
        symbol,
        day,
        entry,
        leave,
        300,
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
    )


def _book(first=FIRST_DAY, second=SECOND_DAY, per_day: int = 8) -> list[mx.Trip]:
    trips, i = [], 0
    for d in range(8):
        for k, net in enumerate((first if d < 4 else second)[:per_day]):
            i += 1
            trips.append(_trip(i, f"2026-01-{5 + d:02d}", net, "WIDGETOIL", k * 5))
    for k in range(5):
        i += 1
        trips.append(_trip(i, f"2026-03-{2 + k:02d}", -10, "WIDGETIDX", 0))
    return trips


class _Rows(HTMLParser):
    """The rows of every table whose opening tag matches ``marker``, as lists of cell text."""

    def __init__(self, marker: str):
        super().__init__()
        self.marker, self.rows, self._in, self._cell, self._row = marker, [], 0, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and self.marker in dict(attrs).get("class", "") + str(dict(attrs)):
            self._in += 1
        elif self._in and tag == "tr":
            self._row = []
        elif self._in and tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "table" and self._in:
            self._in -= 1
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _rows(html: str, marker: str) -> dict[str, list[str]]:
    p = _Rows(marker)
    p.feed(html)
    return {r[0]: r[1:] for r in p.rows if r}


def _chart(html: str) -> str:
    """Every chart on the page, the markup between its opening and closing tag."""
    return "".join(re.findall(r'<figure[^>]*data-chart="hidden-halves".*?</figure>', html, re.S))


def test_a_book_with_enough_trades_draws_one_chart_above_its_table():  # gate 1
    html = fact_page("hidden", trips=_book())
    assert html.count('data-chart="hidden-halves"') == 1, "the chart is not built yet"
    assert html.index('data-chart="hidden-halves"') < html.index('data-table="hidden"')
    chart = _chart(html)
    assert "<svg" in chart and 'role="img"' in chart
    assert "WIDGETOIL" in chart and "WIDGETIDX" not in chart


def test_the_chart_draws_through_charts_py(monkeypatch):  # gate 3
    assert hasattr(charts, "halves_chart"), "charts.halves_chart is not built yet"
    drawn, texted = [], []
    rate_chart, text_table = charts.rate_chart, charts.text_table
    monkeypatch.setattr(
        charts, "rate_chart", lambda *a, **k: drawn.append(a) or rate_chart(*a, **k)
    )
    monkeypatch.setattr(
        charts, "text_table", lambda *a, **k: texted.append(a) or text_table(*a, **k)
    )
    fact_page("hidden", trips=_book())
    assert drawn and texted


def test_the_chart_figures_equal_the_tables():  # gate 3
    html = fact_page("hidden", trips=_book())
    table = _rows(html, "data-table")
    chart = _rows(_chart(html), "table")
    assert chart, "the chart carries no text table yet"
    for label in LABELS:
        assert label in chart and label in table, label
        assert chart[label][:2] == table[label][:2], label
    assert table["Net per trade"][0] != table["Net per trade"][1]


def test_the_table_keeps_every_row_one_tap_under_the_chart():  # gate 2
    html = fact_page("hidden", trips=_book())
    assert 'data-chart="hidden-halves"' in html, "the chart is not built yet"
    chart_end = html.index("</figure>", html.index('data-chart="hidden-halves"'))
    folded = re.search(
        r"<details[^>]*>(?:(?!</details>).)*?data-table=\"hidden\"", html[chart_end:], re.S
    )
    assert folded, "the table is not folded under the chart yet"
    rows = _rows(html, "data-table")
    for _key, label in SF.HIDDEN_ROWS:
        assert label in rows, label
    assert "Change, second half against first" in rows
    assert "Whole days shuffled between the halves: p" in rows
    fold = html[chart_end : html.index('class="body table-note"', chart_end)]
    assert "<script" not in fold.lower()  # a trader page's fold needs no script


def test_the_notes_are_unchanged():  # gate 2
    html = fact_page("hidden", trips=_book())
    text = page_text(html)
    assert "Plain counts, not a finding." in text
    assert "shuffles of whole days between the halves, either way, that moved net per trade" in text
    assert "It counts shuffles. It is not a finding." in text


def test_a_book_under_the_minimum_draws_no_chart():  # gate 3
    trips = [t for t in _book() if t.symbol == "WIDGETIDX"]
    html = fact_page("hidden", trips=trips)
    assert "WIDGETIDX" in html
    assert 'data-chart="hidden-halves"' not in html
    assert "<svg" not in _chart(html)


def test_net_per_trade_is_two_bars_from_one_zero_line_coloured_by_sign():  # rules
    html = fact_page("hidden", trips=_book())
    chart = _chart(html)
    assert chart.count("hh-bar--gain") == 1 and chart.count("hh-bar--loss") == 1
    assert len(re.findall(r'class="hh-zero"', chart)) == 1
    gain = re.search(r'<rect[^>]*class="hh-bar hh-bar--gain"[^>]*>', chart).group(0)
    loss = re.search(r'<rect[^>]*class="hh-bar hh-bar--loss"[^>]*>', chart).group(0)
    z = float(
        re.search(r'<line[^>]*class="hh-zero"[^>]*>', chart).group(0).split('y1="')[1].split('"')[0]
    )
    gy, gh = (float(re.search(rf'{a}="([\d.]+)"', gain).group(1)) for a in ("y", "height"))
    ly = float(re.search(r'y="([\d.]+)"', loss).group(1))
    assert abs(gy + gh - z) < 0.1, "a gain stands on the zero line"
    assert abs(ly - z) < 0.1, "a loss hangs from the zero line"
    assert "−" in _rows(_chart(html), "table")["Net per trade"][1]  # the minus sign says it too


def test_the_rate_is_ink_never_green_or_red():  # rules
    chart = _chart(fact_page("hidden", trips=_book()))
    rate_part = chart.split("hh-zero")[0]
    assert "gain" not in rate_part and "loss" not in rate_part
    assert "hh-win" in rate_part and "hh-need" in rate_part


def test_the_chart_calls_no_half_better_or_worse_and_no_trend():  # do not
    chart = _chart(fact_page("hidden", trips=_book()))
    assert chart, "the chart is not built yet"
    text = page_text(chart).lower()
    for word in (
        "better",
        "worse",
        "improv",
        "trend",
        "finding",
        "chance",
        "rank",
        "best",
        "worst",
    ):
        assert word not in text, word


def test_a_half_under_thirty_trades_still_draws_its_net_and_marks_no_rate():
    html = fact_page("hidden", trips=_book(per_day=5))  # 40 trades, 20 in a half
    chart = _chart(html)
    assert chart.count("hh-bar--gain") == 1 and chart.count("hh-bar--loss") == 1
    assert "hh-win" not in chart and "hh-need" not in chart
    assert _rows(chart, "table")["You win"] == _rows(html, "data-table")["You win"][:2]


def test_a_half_with_too_few_trades_is_hatched_and_says_so_never_coloured():
    chart = _chart(fact_page("hidden", trips=_book(per_day=5)))
    assert chart.count("chart__hatch") == 2
    assert "not enough trades yet" in page_text(chart)
    assert "gain" not in chart.split("hh-zero")[0] and "loss" not in chart.split("hh-zero")[0]


class _Focusable(HTMLParser):
    """Every focusable element that sits inside a .visually-hidden element, as its opening tag."""

    def __init__(self):
        super().__init__()
        self.stack, self.found = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        hidden = "visually-hidden" in (a.get("class") or "").split()
        focusable = (
            (tag == "a" and "href" in a)
            or tag in ("button", "input", "select", "textarea", "summary")
            or "tabindex" in a
        )
        if focusable and any(h for _, h in self.stack):
            self.found.append(f"<{tag} {a}>")
        if tag not in ("br", "img", "input", "meta", "link", "hr", "col", "source", "wbr"):
            self.stack.append((tag, hidden))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def test_the_hidden_text_table_is_plain_text_and_nothing_hidden_takes_focus():
    html = fact_page("hidden", trips=_book())
    hidden = re.search(
        r'<div class="[^"]*visually-hidden[^"]*"[^>]*>(.*?)</div>', _chart(html), re.S
    )
    assert hidden, "the chart's text table is not built yet"
    assert "<a " not in hidden.group(1), "a link a keyboard user can't see"
    probe = _Focusable()
    probe.feed(html)
    assert probe.found == [], probe.found


def test_the_chart_figures_are_the_tables_as_text_and_the_tables_figures_open_their_trades():
    html = fact_page("hidden", trips=_book())
    chart = _rows(_chart(html), "table")
    table = _rows(html, "data-table")
    for label in LABELS:
        assert chart[label][:2] == table[label][:2], label
    folded = re.search(r'<table class="table" data-table="hidden">.*?</table>', html, re.S).group(0)
    links = re.findall(r'<a class="figure-link" href="([^"]+)"', folded)
    assert links and all(h.startswith("/mirror/fact/hidden/trades") for h in links)
    assert any("half=first" in h for h in links) and any("half=second" in h for h in links)
