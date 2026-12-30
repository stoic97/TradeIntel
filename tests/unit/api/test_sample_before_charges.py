"""TICKET-1179: the sample says its figures are before charges, and that a trader's own report
counts his.

The sample tradebook stays gross (ruled 1 Dec, confirmed by Pawan 4 Dec): its trades are made
up, so no charges are worked out on them. Every real page counts charges since 1111, so each
/sample page that shows a rupee result says so, in one line, where a real page carries its
charges line: on home, the slot the calculated-charges line takes; on a chapter, a fact and a
list of trades, the slot of the gross sentence (which stays: 1111 pins it); on a trading day,
under the day's count, as a chapter carries it under its own.

The words are checked against the D9-signed text typed below from the ticket, not against the
module that prints them (rule 16), token for token (rule 17). The negative space (rule 18):
no trader's own page carries the line, including a trader who uploaded the very file the
sample is read from.
"""

from __future__ import annotations

import re
from html import unescape

from services.production.api import scope_map as SM
from tests.helpers.read_again import words
from tests.helpers.upload import upload

# D9 signed by Pawan, 7 Dec 2026 11:05 IST, TICKET-1179 comment 17943, word for word.
SIGNED = (
    "These figures are before charges, because the sample's trades are made up. "
    "Your own report counts your charges."
)

# 1111's gross sentence, as _components.gross_line says it (unchanged by this ticket).
GROSS = "Your export has no charges column, so every rupee figure below is gross"

LINE = re.compile(r'<p\b[^>]*\bdata-charges-line="sample"[^>]*>(.*?)</p>', re.DOTALL)


def _main(html: str) -> str:
    return html[html.index("<main") : html.index("</main>")]


def _said(html: str) -> str:
    return words(_main(html))


def _lines(html: str) -> list[str]:
    """The sample's charges line as it is marked on the page, each as a reader gets it."""
    return [" ".join(unescape(re.sub(r"<[^>]+>", " ", p)).split()) for p in LINE.findall(html)]


def _sample_pages_with_rupees(rendered_site) -> dict[str, str]:
    pages = {
        path: page.html
        for path, page in rendered_site.sample.items()
        if page.status == 200 and "<main" in page.html
    }
    shown = {path: html for path, html in pages.items() if "₹" in _said(html)}
    assert len(shown) > 20, sorted(pages)  # home, chapters, facts, their lists, the days
    return shown


# ---------- gate 1 and 3a: on every sample page with a rupee result, once ----------


def test_every_sample_page_with_a_rupee_result_carries_the_line_once(rendered_site):
    missing = {
        path: len(_lines(html))
        for path, html in _sample_pages_with_rupees(rendered_site).items()
        if len(_lines(html)) != 1
    }
    assert not missing, missing


def test_the_sample_walk_reaches_every_kind_of_page(rendered_site):
    kinds = {
        re.sub(r"/[^/]+$", "/*", p) if p.startswith("/sample/day/") else p
        for p in _sample_pages_with_rupees(rendered_site)
    }
    assert "/sample" in kinds
    assert "/sample/day/*" in kinds
    assert any(p.startswith("/sample/chapter/") for p in kinds)
    assert any(re.fullmatch(r"/sample/fact/[\w-]+", p) for p in kinds)
    assert any(re.fullmatch(r"/sample/fact/[\w-]+/trades", p) for p in kinds)


# ---------- gate 3c: the signed words, token for token ----------


def test_the_line_is_the_signed_text_token_for_token(rendered_site):
    tokens = SIGNED.split()
    for path, html in _sample_pages_with_rupees(rendered_site).items():
        for line in _lines(html):
            assert line.split() == tokens, (path, line)
        assert SIGNED in _said(html), path


# ---------- gate 1: where the real pages carry their charges line ----------


def test_on_sample_home_it_takes_the_calculated_lines_slot(rendered_site):
    said = _said(rendered_site.sample["/sample"].html)
    # Moved by hand (Scope's first page as one story, 26 Dec 2026): the charges' slot is in Where
    # the money went, under the result it explains, no longer a pill above the result.
    assert said.index("Where the money went") < said.index(SIGNED) < said.index("Start here")


def test_a_real_home_carries_its_charges_line_in_that_same_slot(client):
    """The comparison Pawan's build note asks for: the same position, a different sentence."""
    assert upload(client, content=_CALCULATED, name="tradebook_charges.csv").status_code in (
        302,
        303,
    )
    said = words(_main(client.get("/mirror").text))
    # Moved by hand (one story, 26 Dec 2026): the same slot, in Where the money went.
    assert (
        said.index("Where the money went")
        < said.index("Charges (calculated, not from your broker):")
        < said.index("Your books")
    )
    assert SIGNED not in said


def test_on_chapters_facts_and_lists_it_stands_just_before_the_gross_sentence(rendered_site):
    pages = {
        p: page.html
        for p, page in rendered_site.sample.items()
        if re.fullmatch(r"/sample/(chapter/\d+|fact/[\w-]+(/trades)?)", p) and page.status == 200
    }
    with_gross = {p: html for p, html in pages.items() if GROSS in _said(html)}
    assert len(with_gross) > 10, sorted(pages)
    for path, html in with_gross.items():
        assert f"{SIGNED} {GROSS}" in _said(html), path


def test_on_a_trading_day_it_stands_under_the_days_count(rendered_site):
    days = {
        p: page.html
        for p, page in rendered_site.sample.items()
        if p.startswith("/sample/day/") and page.status == 200
    }
    assert days
    for path, html in days.items():
        assert re.search(r"opened this day\. " + re.escape(SIGNED), _said(html)), path


def test_on_every_chapter_and_fact_it_is_one_tap_behind_before_charges(client):
    """Where the real pages' sentence stands since TICKET-1235: in the page's notes, and the two
    words that open it stay by the figures. That the trades are invented is never behind a tap."""
    chapters = [f"/sample/chapter/{c.number}" for c in SM.CHAPTERS]
    for url in chapters + [f"/sample/fact/{key}" for key in SM.FACTS]:
        main = _main(client.get(url).text)
        notes = re.search(r'<details class="page-notes".*?</div>\s*</details>', main, re.DOTALL)
        assert notes, url
        rest = main.replace(notes.group(0), "")
        assert len(_lines(notes.group(0))) == 1 and not _lines(rest), url
        assert rest.count('href="#before-charges"') == 1, url
        assert "Sample trader, invented." in words(rest), url


# ---------- gate 2: nothing the sample counts changes ----------


def test_the_sample_keeps_its_gross_sentence_beside_the_line(rendered_site):
    said = _said(rendered_site.sample["/sample"].html)
    assert GROSS in said
    assert "calculated, not from your broker" not in said


# ---------- gate 3b: never on a trader's own page (rule 18) ----------


def _own(walk) -> dict[str, str]:
    return {
        path: page.html
        for path, page in walk.items()
        if not path.startswith("/sample") and not (page.path or "").startswith("/sample")
    }


def test_no_page_of_a_trader_who_uploaded_the_sample_file_carries_it(rendered_site):
    """'homeward' and 'numbersreader' read the demo file, the sample's own trades, as theirs."""
    pages = _own(rendered_site.home) | _own(rendered_site.numbers)
    assert len(pages) > 30
    carrying = [
        p
        for p, html in pages.items()
        if 'data-charges-line="sample"' in html or SIGNED in words(html)
    ]
    assert not carrying, carrying


def test_no_page_of_any_figure_scene_carries_it(rendered_site):
    carrying = [
        (scene, p)
        for scene, walk in rendered_site.scenes.items()
        for p, html in _own(walk).items()
        if 'data-charges-line="sample"' in html or SIGNED in words(html)
    ]
    assert rendered_site.scenes
    assert not carrying, carrying


def test_a_trader_whose_charges_were_calculated_never_sees_it(client):
    assert upload(client, content=_CALCULATED, name="tradebook_charges.csv").status_code in (
        302,
        303,
    )
    for path in ("/mirror", "/mirror/chapter/1", "/mirror/fact/money", "/mirror/fact/money/trades"):
        page = client.get(path)
        assert page.status_code == 200, path
        assert SIGNED not in words(page.text), path
        assert 'data-charges-line="sample"' not in page.text, path


# Made-up Dhan rows: two round trips of a made-up contract on or after 1 Oct 2024, when the
# rate table starts, so the upload's charges are calculated.
_HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)


def _trip(day: str) -> list[str]:
    contract = "WIDGETOIL 17 OCT 6950 CALL"
    return [
        f"{day},10:00:00,{contract},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
        f"{day},10:30:00,{contract},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    ]


_CALCULATED = ("\n".join([_HEADER, *_trip("2024-10-01"), *_trip("2024-10-02")]) + "\n").encode()
