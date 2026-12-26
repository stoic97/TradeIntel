"""Batch 3 of Phase 4 (handoff 10): the import check and the Journal pages.

Each page moves onto layout.html and the kit's markup and keeps the app's own words
(handoff 6, 11), frozen here from the pages as they read before the move. Two things
change, both on purpose: counts are written by the count filter (1,240), and a
Journal's trade result by the rupees filter (−₹1,200, not -1,200) - the route now
hands the page the figure instead of a string it formatted itself. And the import
check no longer adds up its own days: the route says whether it is a first upload
(T7, test_formatting's arithmetic check).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.helpers.restyle_journal_pages import CONTEXT, PROMPTS
from tests.unit.api.templating import TEMPLATES, template_env

SAID = {
    # 1325: the first line says what the check needs from him, here one row not read and
    # one duplicate group. 1327 (the ruling on the ticket: one name, one thing): that row
    # "couldn't be read", and "Rows set aside" counts every row not read as a trade, with
    # one line per kind under it. New words, for D9 on that ticket.
    "import_review.html#first": (
        "‹ Home Your upload What we read 1 row couldn't be read. 1 trade may be a duplicate; confirm it. Rows in the file 1,240 rows Rows we could read 1,236 rows Rows set aside 4 rows 1 couldn't be read 3 are the broker's own lines Trades rebuilt 410 trades See your record — what these trades say, with the trades behind every line. This export has no charges column, so every rupee figure from it is gross — before brokerage and taxes. Scope has not calculated charges for these trades. 1 row we could not read Kept, not discarded. Each one says why. Row Why 12 no price Possible duplicates (1 group) Identical rows can be two real fills a second apart, or the same trade recorded twice. We cannot tell from the file, so we kept all of them. You can tell. 2 identical rows 2026-09-07,NIFTY,BUY,50,101.5 This is one trade recorded twice Days in this upload 2 trading days, from 07 Sep 2026 to 08 Sep 2026. All of them are new to Scope. Show all 2 days Every day, with its row count Day Rows 07 Sep 2026 120 08 Sep 2026 90 Read by Scope version abc123. Every figure above can be reproduced from your file and these versions. See your record"
    ),
    "import_review.html#later": (
        "‹ Home Your upload What we read Rows in the file 1,240 rows Rows we could read 1,236 rows Rows set aside 4 rows 4 are the broker's own lines Trades rebuilt 410 trades See your record — what these trades say, with the trades behind every line. Days in this upload Since your last upload, 1 day changed: 08 Sep 2026. 08 Sep 2026 has fewer rows than before. Show all 2 days Day Rows before Rows now 07 Sep 2026 120 120 unchanged 08 Sep 2026 90 80 fewer than before Read by Scope version abc123. Every figure above can be reproduced from your file and these versions. See your record"
    ),
    "import_review.html#refused": (
        "‹ Home Your upload What we read This looks like a profit-and-loss statement. Upload a different file"
    ),
    # TICKET-1387: the Journal tab, typed from its D9 list and 1388's: no answers yet, so the
    # tracker says what unlocks it; every day looked back at; one day under Your days. A quote
    # mark or apostrophe inside a sentence the tracker writes reads as its HTML entity here.
    "journals.html": (
        "Your Journal Your file shows what you did. Your look-backs show why, and Scope keeps count. "
        "Your tracker How many of your trades end at your stop or target? 0 of 10 "
        "Only your answers can tell. 10 more to &#34;How did it end?&#34; and Scope starts counting. "
        "Ended at your stop or target ? of 100 Remembered why ? of 100 "
        "Your file can&#39;t tell these; only your answers can. Answer &#34;How did it end?&#34; on "
        "10 more trades and Scope fills them in. Then, week by week, you see them move. 0 of 10 "
        "You've looked back at every day. Your next upload brings new ones, 3 taps each. "
        "How your trades ended All you've said › All your answers so far. Only your look-backs can "
        "show these. Answer &#34;How did it end?&#34; on 10 more trades to see how many ended at "
        "your stop or target, against the ones you closed by hand, and how many of each made money. "
        "Your days Every day › Tue 8 −₹1,200 ✓ ✓ looked back · outlined: next to look back at"
    ),
    "journals.html#none": (
        "Your Journal Your file shows what you did. Your look-backs show why, and Scope keeps count. "
        "Your Journals start with your first upload. Send us a tradebook and one is written for "
        "every complete trading day in it."
    ),
    # TICKET-906 (gate 1): the catch-up list became a month calendar, so its sentence about
    # "every other day, newest first" went - the calendar holds every day. New words, pending
    # D9: the month's name, Mon-Sun, "worth a look" / "answered" (read aloud on a cell) and
    # the two key labels. "Back to your Journals" is the page's own earlier link.
    "journals_catch_up.html": (
        "Journals Earlier Journals Back to your Journals. September 2026 Mon Tue Wed Thu Fri Sat Sun 1 2 3 4 5 6 7 8, worth a look, answered 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 Worth a look Answered 01 Sep 2026 – 02 Sep 2026"
    ),
    "journal.html": (
        "Journal 08 Sep 2026 Your Journals Version 2. A later upload changed this period. The earlier version is kept. You took 8 trades. Your worst came at 10:00. The trades, one at a time Nothing on this page is required. In the order you opened them. 10:00 · WIDGETOIL 5000 CE · Buy · 1 lot · Held 10 min — −₹1,200 What was the trade? My setup Just wanted to be in Written before Where was your stop? 100 Your note Written before tired One question, and it changes nothing about your account Would you pay for this? Yes No Maybe Send"
    ),
}


def render(case: str) -> str:
    name = case.split("#")[0]
    return (
        template_env()
        .get_template(name)
        .render(title="T", csrf_token="x", changed_ids={3}, earlier_id=2, **CONTEXT[case])
    )


def words(html: str) -> str:
    """What the page says in its main column, as read aloud: decoration left out."""
    main = html.split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1]
    main = re.sub(r'<span[^>]*aria-hidden="true"[^>]*>[^<]*</span>', " ", main)
    text = " ".join(re.sub(r"<[^>]+>", " ", main).split())
    return re.sub(r"\( | (?=[).,])", lambda m: m.group(0).strip(), text)


@pytest.mark.parametrize("name", sorted({c.split("#")[0] for c in CONTEXT}))
def test_the_page_stands_on_the_layout(name):
    source = (TEMPLATES / name).read_text()
    assert '{% extends "layout.html" %}' in source and "base.html" not in source


@pytest.mark.parametrize("case", list(CONTEXT))
def test_it_says_what_it_said_before(case):
    assert words(render(case)) == SAID[case]


def test_the_import_check_does_not_add_up_its_days():
    """It summed rows_before to tell a first upload; the route says so now."""
    source = (TEMPLATES / "import_review.html").read_text()
    assert "|sum" not in source and "first_upload" in source  # <summary> is not a sum
    route = Path("services/production/api/routes_upload.py").read_text()
    assert "first_upload = sum(d.rows_before for d in days) == 0" in route


def test_the_import_check_is_the_kits_ledger():
    page = render("import_review.html#first")
    assert '<dl class="facts-list">' in page and "<dd>1,240 rows</dd>" in page
    assert '<a class="link import__next" href="/">' in page
    assert '<div class="screen__actions"><a class="btn btn--primary btn--block" href="/">' in page
    assert (
        'action="/imports/7/confirm-duplicates"' in page and 'name="dup_group" value="g1"' in page
    )


def test_a_journals_trade_result_is_written_by_the_rupees_filter():
    page = render("journal.html")
    assert '<span class="num num--label num--loss">−₹1,200</span>' in page
    route = Path("services/production/api/routes_journal.py").read_text()
    # The route passes a number, never a written figure: the trade's own, or its one figure as
    # the day page prints it (scope_map.trade_nets, 1167).
    assert '"net": printed.get(t["trip_id"], t["net"]),' in route


def test_the_journal_pages_are_on_the_journal_tab():
    for case in ("journals.html", "journals_catch_up.html", "journal.html"):
        assert 'href="/journals" aria-current="page"' in render(case), case


def test_a_journal_keeps_its_field_names():
    """TICKET-1151: the card's chips post their field's name; nothing on the page is typed."""
    page = render("journal.html")
    for name, _ in PROMPTS:
        assert f'name="{name}"' in page
    assert "<textarea" not in page
    assert 'name="free_text"' not in page and 'action="/journals/3/wtp"' in page
