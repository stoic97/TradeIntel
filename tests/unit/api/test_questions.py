"""TICKET-1308: /questions, the questions traders ask before they hand over a tradebook.

One public page in Scope's own words. Every answer is four sentences or fewer, and every fact in
it is read from, or pinned to, the code that makes it true: the brokers to the reader registry
and brokers.py, the file limit to the journal constants, deletion and safety to the consent text
and the data-flow map, charges to the rate table. The words are typed here from the D9 request
on the ticket (comment 18624, signed by rikk in 18625), not read back from questions.py.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from fastapi.testclient import TestClient

from services.production.accounts import consent as cs
from services.production.api import brokers
from services.production.api.app import create_app
from services.production.charges import rates
from services.production.ctr.adapters.base import Rejection
from services.production.ctr.intake import outcomes
from services.production.journal import constants as k
from services.production.mirror import metrics
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED
from tests.helpers.read_again import words

REPO = Path(__file__).resolve().parents[3]

TITLE = "Questions before you start"
INTRO = "What traders ask before they hand us a tradebook, answered from how Scope works today."
SIGNED = [
    (
        "What does Scope do?",
        "Scope reads the trades in your broker's file and shows where your results came from, "
        "trade by trade. It says what happened, in counts and rupees, and leaves the reading to "
        "you. It never says what to buy or sell, and it never places an order.",
    ),
    (
        "Which brokers can I bring?",
        "Scope reads tradebook files from Dhan, Groww, Zerodha and Fyers. Direct connections "
        "are opening one broker at a time; until yours is open, upload its file. For every other "
        "broker we show where to download its tradebook.",
    ),
    (
        "My broker isn't on the list. Can I still use Scope?",
        "Choose Other broker and type its name. We show the steps to download its tradebook and "
        "record that you asked. The brokers traders ask for most are the next ones we read.",
    ),
    (
        "Which trades does Scope read?",
        "Shares, whether closed the same day or held, and futures and options on indices and "
        "stocks. Commodity trades are read where your broker's file carries what we need. A row "
        "we can't read is listed with the reason, never guessed.",
    ),
    (
        "How much history should I bring?",
        "All of it, if you can: every year and every segment you trade. Several files can go in "
        "together, and a trade that sits in two files is counted once. Most pages need 30 trades "
        "in a group before they say anything about it.",
    ),
    (
        "How big can a file be?",
        "Up to 10 MB each. A larger export can be split by year or segment and dropped in "
        "together.",
    ),
    (
        "Is my data safe, and can I delete it?",
        "Your file is stored encrypted, and no third party receives it. Delete everything from "
        "your account page whenever you want: your file, everything built from it and every "
        "Journal go at once, and backups roll off within 30 days.",
    ),
    (
        "Why does connecting Zerodha or Upstox need my own app?",
        "Zerodha and Upstox let an outside service read trades only through an app made on the "
        "trader's own account. You make a free one in their developer pages once, then sign in "
        "on their own page each morning. Scope keeps the app's key and secret encrypted, never "
        "sees your password, and deletes them when you disconnect.",
    ),
    (
        "How are charges worked out?",
        "Each order is charged at the rates in force on its own date: STT, exchange charges, the "
        "SEBI fee, stamp duty and GST, from a dated table of the published rates, plus your "
        "broker's brokerage. Where your broker's own file of charges covers a day, that day takes "
        "your broker's figures. Trades before 1 October 2024, when the table starts, stay before "
        "charges.",
    ),
    (
        'What does "before charges" mean?',
        "It is what your trades made or lost before brokerage, taxes and exchange fees came off. "
        "A page says so whenever it can't take charges off, so a figure is never shown as net "
        "when it isn't.",
    ),
]
CONNECT_LIVE = "You can also connect {names}, and your new trades come in each time you open Scope."


def page_module():
    """The page's module, imported when a test runs, so a missing module fails that test."""
    return importlib.import_module("services.production.api.questions")


def visitor() -> TestClient:
    return TestClient(create_app())


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!])\s+(?=[A-Z\"])", text.strip()) if s]


# ---------- gate 1: the page, public, every question, four sentences or fewer ----------


def test_the_page_is_public_and_says_every_signed_question_and_answer():
    page = visitor().get("/questions", follow_redirects=False)
    assert page.status_code == 200
    text = words(page.text)
    assert TITLE in text and INTRO in text
    for q, a in SIGNED:
        assert words(q) in text, q
        assert words(a) in text, q


def test_the_module_holds_the_signed_words_in_order():
    assert [(q, a) for q, a in page_module().answers()] == SIGNED


def test_every_answer_is_four_sentences_or_fewer():
    for q, a in page_module().answers():
        assert len(_sentences(a)) <= 4, (q, _sentences(a))


def test_answers_are_open_text_and_details_only_with_script():
    page = visitor().get("/questions").text
    assert page.count("<details") == len(SIGNED)
    assert page.count("<details open") == len(SIGNED), "open without script"
    assert "js/questions.js" in page


# ---------- gate 2: every fact pinned to its source ----------


def test_the_brokers_answer_reads_the_reader_registry():
    readable = outcomes.readable_brokers()
    assert readable == ("Dhan", "Groww", "Zerodha", "Fyers")
    assert (
        page_module().listed(readable)
        in dict(page_module().answers())["Which brokers can I bring?"]
    )


def test_a_live_connection_changes_the_brokers_answer(monkeypatch):
    zerodha = brokers.BY_KEY["zerodha"]
    live = type(zerodha)(**{**zerodha.__dict__, "connect": True})
    monkeypatch.setattr(
        brokers, "BROKERS", tuple(live if b.key == "zerodha" else b for b in brokers.BROKERS)
    )
    answer = dict(page_module().answers())["Which brokers can I bring?"]
    assert CONNECT_LIVE.format(names="Zerodha") in answer
    assert "Direct connections are opening" not in answer


def test_no_connection_is_live_on_main_today():
    assert not any(b.connect for b in brokers.BROKERS)


def test_other_broker_asks_are_counted():
    assert "counted" in brokers.ASKED
    assert brokers.clean_name("Some Broker") == "Some Broker"


def test_a_row_that_cant_be_read_carries_its_reason():
    assert "reason" in Rejection.__dataclass_fields__


def test_the_history_answer_uses_the_reports_own_minimum():
    assert metrics.BOOK_ROW_MINIMUM == 30


def test_the_size_answer_is_the_upload_limit():
    assert k.MAX_UPLOAD_BYTES == 10 * 1024 * 1024


def test_the_safety_answer_matches_the_consent_and_the_data_flow_map():
    assert "No third party receives the file" in cs.CURRENT.who_can_access
    assert "30 days" in cs.CURRENT.what_deletion_covers
    assert "every Journal" in cs.CURRENT.what_deletion_covers
    flow = (REPO / "docs/runbooks/data-flow-map.md").read_text(encoding="utf-8")
    assert "Yes, Fernet" in flow
    assert visitor().get("/account/delete", follow_redirects=False).status_code in (303, 302)


def test_the_app_answer_matches_consent_version_3():
    assert "key and secret of the app you make there" in cs.BROKER_PULL.what_we_fetch
    assert "never" in cs.READ_ONLY_HEAD and "places" in cs.READ_ONLY_HEAD
    assert "Scope never asks for it" in brokers.PASSWORD_STAYS


def test_the_charges_answer_names_the_table_start_date():
    assert str(rates._shipped()[0]) == "2024-10-01"
    assert "1 October 2024" in dict(page_module().answers())["How are charges worked out?"]
    charges_page = (REPO / "services/production/api/templates/charges.html").read_text(
        encoding="utf-8"
    )
    assert "Before charges" in charges_page


# ---------- gate 3: Scope's own words, no claim ----------


def test_no_answer_uses_a_never_used_word_or_a_claim():
    for q, a in page_module().answers():
        said = f"{q} {a}".lower()
        for word in NEVER_USED:
            assert not re.search(rf"\b{re.escape(word)}\b", said), (q, word)
        for pattern, why in CLAIM_PATTERNS:
            assert not re.search(pattern, said), (q, why)


def test_the_page_carries_nothing_of_a_trader_and_no_absolute_asset():
    page = visitor().get("/questions").text
    assert "csrf_token" not in page.split("<main", 1)[1]
    assert not re.search(r'(src|href)="https?://(?!plusev\.in)', page)


# ---------- gate 4: the ways in ----------


def test_the_door_links_to_the_questions_beside_sign_in():
    page = visitor().get("/").text
    bar = page.split('<div class="stage__bar">', 1)[1].split("</div>", 1)[0]
    # The door keeps its 60 words (1254's ruling), so the way in is an icon with a spoken name.
    assert re.search(
        r'<a class="link link--on-navy door__questions" href="/questions" '
        r'aria-label="Questions"[^>]*><svg',
        bar,
    )
    assert "Questions" not in words(bar)


def test_step_one_links_to_the_questions():
    template = (REPO / "services/production/api/templates/connect/choose.html").read_text(
        encoding="utf-8"
    )
    assert 'href="/questions">Questions before you start</a>' in template


def test_the_account_page_links_to_the_questions():
    template = (REPO / "services/production/api/templates/account.html").read_text(encoding="utf-8")
    assert re.search(r'href="/questions"><span class="body">Questions</span>', template)
