"""TICKET-1295: every chart whose marks open trades says so, in one caption line from one macro.

Every figure in Scope already opens its trades, but nothing on a chart said so. ``chart_caption``
in ``_components.html`` draws one line under a chart, in the page's small text, in words that fit
its mark. The words are typed below from the D9 request on the ticket (comment 18575, signed by
rikk in 18576), not read back from the template.

The scan reads the report pages of the rendered site the whole-site scans already share, so it
adds no walk of its own: a chart (an ``<svg role="img">``) whose marks are links must have a
caption before the next chart, and a caption must sit under a chart whose marks are links. The
dial is not a chart of trades (its wedges open chapters), so it is not read here.
"""

from __future__ import annotations

import re

import pytest

from services.production.api.app import TEMPLATES

# ---------- the words, typed from comment 18575 (D9-signed in 18576) ----------
SIGNED = {
    "bar": "Tap any bar to see those trades",
    "day": "Tap a day to see its trades",
    "hour": "Tap an hour to see its trades",
    "row": "Tap a row to see its trades",
    "table": "Each row below opens its trades",
    # A chart whose bars open days, not trades: the worst-days page's days by result (1292).
    "band_days": "Tap a bar to see those days",
}

REPORT_PAGE = re.compile(r"^/(mirror|numbers|scope/hero|sample)(/|\?|$)")
CHART = re.compile(r"<svg\b([^>]*)>(.*?)</svg>", re.S)
CAPTION = re.compile(r'<p class="chart-caption[^"]*" data-chart-caption="(\w+)">([^<]*)</p>')
DIAL = "scope__svg"


def caption(mark: str) -> str:
    template = TEMPLATES.env.from_string(
        '{% from "_components.html" import chart_caption %}{{ chart_caption(mark) }}'
    )
    return template.render(mark=mark)


def problems(html: str) -> list[str]:
    """Each chart in page order: one whose marks open trades must have a caption before the next
    chart; a caption must sit under such a chart, once."""
    events: list[tuple[int, str]] = []
    for m in CHART.finditer(html):
        attrs, inner = m.group(1), m.group(2)
        if 'role="img"' not in attrs or DIAL in attrs:
            continue
        before = html[max(0, m.start() - 400) : m.start()]
        opens = "<a " in inner or before.rfind("<a ") > before.rfind("</a>")
        events.append((m.start(), "opens" if opens else "plain"))
    events += [(m.start(), "caption") for m in CAPTION.finditer(html)]
    found: list[str] = []
    waiting, last = False, None
    for _, kind in sorted(events):
        if kind == "opens":
            waiting, last = True, "opens"
        elif kind == "plain":
            if waiting:
                found.append("a chart whose marks open trades has no caption")
            waiting, last = False, "plain"
        else:
            if last != "opens":
                found.append("a caption under a chart whose marks open nothing")
            waiting, last = False, None
    if waiting:
        found.append("a chart whose marks open trades has no caption")
    return found


def report_pages(site) -> dict[str, str]:
    pages: dict[str, str] = {}
    walks = [*site.scenes.values(), site.sample, site.numbers, site.home]
    for walk in walks:
        for path, page in walk.items():
            if page.status == 200 and REPORT_PAGE.match(path) and path not in pages:
                pages[path] = page.html
    return pages


# ---------- gate 1: one macro, the signed words ----------


@pytest.mark.parametrize("mark", sorted(SIGNED))
def test_the_macro_draws_the_signed_words_for_each_mark(mark):
    drawn = caption(mark)
    assert CAPTION.fullmatch(drawn.strip()), drawn
    assert CAPTION.fullmatch(drawn.strip()).group(2) == SIGNED[mark]
    assert "body-small" in drawn


def test_a_mark_with_no_words_draws_nothing():
    assert caption("pie").strip() == ""


# ---------- gate 2: the crawl, both ways ----------


def test_every_report_chart_whose_marks_open_trades_says_so_and_no_other_does(rendered_site):
    pages = report_pages(rendered_site)
    assert any(p.startswith("/mirror") for p in pages)
    wrong = {path: found for path, html in pages.items() if (found := problems(html))}
    assert wrong == {}


def test_each_kind_of_linked_chart_carries_its_own_words(rendered_site):
    said = {
        m.group(1): m.group(2)
        for html in report_pages(rendered_site).values()
        for m in CAPTION.finditer(html)
    }
    for mark in ("bar", "day", "hour"):
        assert said.get(mark) == SIGNED[mark], mark


def test_the_scan_catches_a_missing_caption_and_a_stray_one():
    linked = '<svg role="img" class="x"><a href="/t"><rect/></a></svg>'
    plain = '<svg role="img" class="y"><rect/></svg>'
    said = caption("bar")
    assert problems(linked) == ["a chart whose marks open trades has no caption"]
    assert problems(linked + plain) == ["a chart whose marks open trades has no caption"]
    assert problems(plain + said) == ["a caption under a chart whose marks open nothing"]
    assert problems(linked + said + said) == ["a caption under a chart whose marks open nothing"]
    assert problems(linked + linked + said + plain) == []
    assert problems('<a href="/b"><svg role="img"><rect/></svg></a>' + said) == []
    dial = f'<svg role="img" class="{DIAL}"><a href="/c"></a></svg>'
    assert problems(dial) == []


# ---------- gate 3: no script is needed to read it ----------


def test_the_caption_is_in_the_page_itself_not_left_to_a_script(rendered_site):
    for path, html in report_pages(rendered_site).items():
        for hidden in re.findall(r"<(?:noscript|script)\b.*?</(?:noscript|script)>", html, re.S):
            assert "chart-caption" not in hidden, path
