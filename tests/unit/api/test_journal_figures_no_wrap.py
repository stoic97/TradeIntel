"""A Journal's rupee figures never wrap away from their sign [TICKET-1114].

Gate, as narrowed by rikk in comment 17786 (2 Dec 2026):
  Gate line 2 (the true minus, no en dash) is already met on main: prose._what_happened goes
  through formatting.rupees and prints U+2212. Nothing is owed on it beyond keeping it.
  1. On a Journal page, no rupee figure in a sentence can break between its sign and its digits.
     Each figure goes through Figure and the house no-wrap span, .num, so the sign stays with the
     number. This covers the week and month sentences, and every figure line the one-day view
     renders after 1152.
  2. A rendered-page test: every signed rupee figure in those sentences sits inside one .num
     span, together with its sign.
  3. The 390 px check is the developer's, recorded on the ticket.

The expected figures are worked by hand from the contract fixture
(tests/fixtures/mirror_contract/main.json), as test_journal_day_shape works them:
  2026-09-02 closes -8,000: "finished −₹8,000" and "Down ₹8,000 at 12:30 at worst".
The week and month figures are read from the page and checked against the sentence the prose
module writes for the same facts, so the words are shown unchanged.
"""

from __future__ import annotations

import html as htmllib
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.journal import prose
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

DAY = "2026-09-02"
CSS = Path("services/production/api/static/css/app.css")
MINUS = "−"
SPAN = re.compile(r'<span class="([^"]*\bnum\b[^"]*)">([^<]*)</span>')
FIGURE_TEXT = re.compile(r"^[−+]?₹[\d,]+(\.\d+)?$")
SENTENCES = re.compile(
    r'(<p class="mirror mirror--card"[^>]*>.*?</p>|<figcaption class="body">.*?</figcaption>'
    r'|<p class="body-small">[^<]*<span class="num[^>]*>.*?</p>)', re.DOTALL)


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _day_page(engine, client) -> str:
    journal_id = next(j.id for j in _journals(engine) if j.period_start == DAY == j.period_end)
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:
        client.post(f"/journals/{journal_id}/remember",
                    data={"answer": "yes", "csrf_token": CSRF.search(page).group(1)})
    return client.get(f"/journals/{journal_id}?then=day").text


def _period_page(engine, client, unit) -> str:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=unit)
        sess.commit()
        journal_id = sess.scalars(select(m.Journal).where(m.Journal.unit == unit)).first().id
    return client.get(f"/journals/{journal_id}").text


def _sentences(html: str) -> list[str]:
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    return SENTENCES.findall(main)


def _nowrap(classes: str, inside: str) -> bool:
    """Whether app.css holds a span of these classes, inside this element, on one line."""
    own = {f".{c}" for c in classes.split()}
    for selectors, body in re.findall(r"([^{}]+)\{([^}]*)\}", re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.DOTALL)):
        if not re.search(r"white-space:\s*nowrap", body):
            continue
        for selector in (x.strip() for x in selectors.split(",")):
            parts = selector.split()
            if parts[-1] in own and (len(parts) == 1 or parts[0] in {f".{c}" for c in inside.split()}):
                return True
    return False


def _held_with_its_sign(sentences: list[str], inside_of) -> int:
    """Every rupee figure in these sentences is one whole .num span, and that span holds on one
    line. Returns how many spans there were."""
    seen = 0
    for sentence in sentences:
        for classes, text in SPAN.findall(sentence):
            if FIGURE_TEXT.match(htmllib.unescape(text)):
                seen += 1
                assert _nowrap(classes, inside_of(sentence)), (classes, text)
        left = SPAN.sub("", sentence)
        assert "₹" not in htmllib.unescape(left), f"a rupee figure outside a .num span: {sentence}"
    return seen


def _inside(sentence: str) -> str:
    return "daychart-figure" if sentence.startswith(("<figcaption", '<p class="body-small"')) \
        else "mirror--card"


# ---------- Gate 1 and 2: the one-day view ----------


def test_one_day_figures_each_sit_in_one_nowrap_span_with_their_sign(engine, client):
    page = _day_page(engine, client)
    assert f"finished {MINUS}₹8,000" in htmllib.unescape(re.sub(r"<[^>]+>", "", page))
    seen = _held_with_its_sign(_sentences(page), _inside)
    assert seen >= 2, "the sentence's worst and close figures"


# ---------- Gate 1 and 2: the week and month sentences ----------


@pytest.mark.parametrize("unit", [s.JournalUnit.WEEK, s.JournalUnit.PER_N_TRIPS])
def test_period_net_sits_in_one_nowrap_span_with_its_sign(engine, client, unit):
    page = _period_page(engine, client, unit)
    sentences = _sentences(page)
    assert any("Net " in re.sub(r"<[^>]+>", "", x) for x in sentences), "the net sentence"
    assert _held_with_its_sign(sentences, _inside) >= 1


@pytest.mark.parametrize("unit", [s.JournalUnit.WEEK, s.JournalUnit.PER_N_TRIPS])
def test_period_words_are_byte_identical_with_the_markup_stripped(engine, client, unit):
    """No new words: the paragraphs read as prose.render writes them."""
    page = _period_page(engine, client, unit)
    shown = [htmllib.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in _sentences(page)]
    with make_session(engine) as sess:
        journal = sess.scalars(select(m.Journal).where(m.Journal.unit == unit)).first()
        import json

        from services.production.journal import sections as sec
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        record = loader.load_for(sess, trader)[0]
        facts = sec.with_history(json.loads(journal.sections), record)
        written = [p.strip() for p in prose.render(facts).split("\n\n") if p.strip()]
    for paragraph in written:
        assert paragraph in shown, paragraph


# ---------- PIN: the week's net, typed by hand ----------


def test_pin_week_net_is_exactly_minus_10500_in_one_num_span(engine, client):
    """A PIN of behaviour that is already green on main, not a RED.

    The expected figure is typed by hand from the contract fixture, not read back from the page.
    The week of 2026-09-01..04 holds 18 trips whose nets add to -10,500; the next week's 22 trips
    add to -14,500, and the whole fixture to -25,000 (cross-checks). The sentence reads
    "Net" then the figure with U+2212 and the thousands comma, the whole figure in one .num span.

    The week is picked as the one containing 2026-09-02, not by .first(): with no ordering the
    query could return the second week, whose net is -14,500.
    """
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.WEEK)
        sess.commit()
        journal_id = next(
            j.id for j in sess.scalars(select(m.Journal).where(m.Journal.unit == s.JournalUnit.WEEK))
            if str(j.period_start) <= DAY <= str(j.period_end))
    page = client.get(f"/journals/{journal_id}").text
    spans = [htmllib.unescape(text) for _, text in SPAN.findall(page)]
    assert "−₹10,500" in spans, spans
    plain = htmllib.unescape(re.sub(r"<[^>]+>", "", page))
    assert "Net −₹10,500" in plain


# ---------- KEEP: already true on main, not a RED ----------


@pytest.mark.parametrize("unit", [s.JournalUnit.WEEK, s.JournalUnit.PER_N_TRIPS])
def test_keep_the_net_is_written_with_the_true_minus_and_no_en_dash(engine, client, unit):
    """Gate line 2 of the original ticket, met on main (comment 17786): keep it."""
    text = htmllib.unescape(re.sub(r"<[^>]+>", "", _period_page(engine, client, unit)))
    net = re.search(r"Net ([^\s.]*₹[\d,]+)", text)
    assert net, text
    assert "–" not in net.group(1)
    if net.group(1).startswith(("−", "-", "–")):
        assert net.group(1).startswith(MINUS)


# ---------- Negative space: the one-day lines carry no rupee figure of their own ----------


def test_day_lines_carry_no_rupee_figure_so_none_can_ship_unmarked():
    """prose.day_lines is escaped text on the page; a rupee figure added there would have no
    markup. It must be marked up first, so this fails until someone does."""
    facts = {"trades": {"count": 6}, "fees_available": False,
             "held": {"opened": "2026-08-31", "closed": "2026-09-02", "days": 2, "count": 2}}
    lines = prose.day_lines(facts)
    assert lines and not any("\u20b9" in line for line in lines), lines
