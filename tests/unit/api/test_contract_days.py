"""TICKET-1304, the founder's ruling of 19 Dec on Vishal's review: what a record counts.

A Global Transactions row is one contract on one day, its buys and sells added together. A
record read from it counts **contract-days**, and every page that counts says so: the noun
wherever "trades" would be printed, and one line, once per page, saying why. Figures that need
single trades (time of day, the minute around a click, back-in times, the after-a-loss
sequence, holding time, losing runs) are left out with that line. Rupee totals by day, book and
month are read as usual. A Trade History record is unchanged.

The unit is decided once, by the reader (``outcomes.Adapter.unit``). Every count reaches the
page with that unit's noun (``units.noun``, ``unit_noun`` in a template), and nothing rendered is
rewritten afterwards, so a trader's own words (a note, a journal answer, a rule's words) print
exactly as he wrote them (Vishal's review of 19 Dec; the founder's ruling on it). The made-up
files are the fixture scripts' own.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from scripts import make_dhan_global_fixture as fixture
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.ctr.adapters import units
from services.production.ctr.intake import outcomes
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s_v1
from tests.helpers import dhan_joined_files as joined
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload, upload_client, upload_engine

# The ruling's words, D9-signed on the ticket.
LINE = (
    "Your Dhan Global Transactions file gives one line per contract per day, so Scope counts "
    "contract-days here, not single trades. A Trade History file gives every trade."
)
# TICKET-1464: the file's banner says it in the line's place, once on every page that counts.
BANNER = "not each trade or its time."  # in the raw page, where the apostrophe is escaped
TRADE_HEADER = Path("data/fixtures/dhan_tradebook_sample.csv").read_text().splitlines()[0]
# "trade" or "trades" as a word, as a page would print it (not "trader", "trading", "traded")
TRADE_WORD = re.compile(r"(?<![\w-])[Tt]rades?(?![\w-])")
UNIT_LINE = re.compile(r'<p class="demo-line unit-line"[^>]*>.*?</p>', re.DOTALL)
OTHER_COUNTING_PAGES = ("/", "/numbers", "/journals", "/rules", "/budget", "/challenge")
NUMBER = (
    r"(?:\d[\d,]*|[Oo]ne|[Tt]wo|[Tt]hree|[Ff]our|[Ff]ive|[Ss]ix|[Ss]even|[Ee]ight|[Nn]ine|[Tt]en)"
)
COUNT_OF_TRADES = re.compile(r"(?<![\w-])" + NUMBER + r"(?:\s+[\w-]+)?\s+[Tt]rades?(?![\w-])")
"""A count said in trades: "3 trades", "1 trade", "5 same-day trades", "One trade:"."""
NOT_A_COUNT = ("lose on one trade", "Trades with a risk figure")
"""Words with a number beside "trade" that count nothing of his record: the budget's own
question (how much he would lose on one trade), and a fact's name beside its page number in the
report's list of pages ("18 Trades with a risk figure")."""
INLINE = re.compile(r"</?(?:span|a|b|strong|em|small|abbr|time|tspan)\b[^>]*>")


DAY_LINK = re.compile(r'href="(/mirror/day/\d{4}-\d{2}-\d{2})"')
JOURNAL_LINK = re.compile(r'href="(/journals/\d+)"')


def _pages(client) -> dict[str, str]:
    """Every page the record opens: the report, each fact and its trades, each day, journals."""
    shown: dict[str, str] = {}

    def get(path: str, *, may_be_absent: bool = False) -> str:
        if path not in shown:
            page = client.get(path)
            if may_be_absent and page.status_code == 404:
                return ""  # not every fact has a page of its trades
            assert page.status_code == 200, (path, page.status_code)
            shown[path] = page.text
        return shown[path]

    get("/mirror")
    for key in SM.FACTS:
        get(f"/mirror/fact/{key}")
        get(f"/mirror/fact/{key}/trades", may_be_absent=True)
    for day in sorted({d for html in list(shown.values()) for d in DAY_LINK.findall(html)}):
        get(day)
    journals = get("/journals")
    for journal in sorted(set(JOURNAL_LINK.findall(journals))):
        get(journal)
    return shown


def _main(html: str) -> str:
    """The page's own content, without the site's head and footer."""
    start, end = html.find("<main"), html.find("</main>")
    return html[start:end] if start != -1 and end != -1 else html


def _text(html: str) -> str:
    """What a reader sees and hears of the page's own content: text and spoken labels."""
    body = re.sub(r"<(script|style)\b.*?</\1>", "", _main(html), flags=re.DOTALL)
    heard = " ".join(re.findall(r'(?:aria-label|title|alt)="([^"]*)"', body))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)) + " " + heard


def _phrases(html: str) -> str:
    """What a reader sees and hears, with a bar where a block ends, so a count is read only
    inside its own sentence, label or cell."""
    body = re.sub(r"<(script|style)\b.*?</\1>", "", _main(html), flags=re.DOTALL)
    heard = " | ".join(re.findall(r'(?:aria-label|title|alt)="([^"]*)"', body))
    body = re.sub(r"<[^>]+>", " | ", INLINE.sub(" ", body))
    return re.sub(r"\s+", " ", body) + " | " + heard


def _counts_in_trades(html: str) -> list[str]:
    said = _phrases(UNIT_LINE.sub("", html))
    for words in NOT_A_COUNT:
        said = said.replace(words, "")
    return COUNT_OF_TRADES.findall(said)


def _global_record(client) -> dict[str, str]:
    response = upload(client, content=fixture.build(), name="global-transactions.csv")
    assert response.status_code == 303, response.text[:400]
    pages = _pages(client)
    for path in OTHER_COUNTING_PAGES:
        page = client.get(path)
        assert page.status_code == 200, path
        pages[path] = page.text
    return pages


def test_the_unit_is_the_readers():
    assert outcomes.unit_of("dhan_global_v1") is units.CONTRACT_DAY
    for adapter in outcomes.ADAPTERS:
        if adapter.adapter_id != "dhan_global_v1":
            assert adapter.unit is units.TRADE, adapter.adapter_id
    assert outcomes.unit_of(None) is units.TRADE


def test_the_words_are_the_signed_ones():
    assert units.CONTRACT_DAY.line == LINE
    assert (units.CONTRACT_DAY.one, units.CONTRACT_DAY.many) == ("contract-day", "contract-days")
    assert (units.TRADE.noun(1), units.CONTRACT_DAY.noun(1)) == ("trade", "contract-day")
    assert units.CONTRACT_DAY.noun(2) == "contract-days"


def test_a_global_transactions_record_counts_contract_days_and_never_trades(client):
    pages = _global_record(client)
    counted = 0
    for path, html in pages.items():
        assert not _counts_in_trades(html), (path, _counts_in_trades(html))
        lines = UNIT_LINE.findall(html)
        if "contract-day" in _text(UNIT_LINE.sub("", html)):
            counted += 1
            assert len(lines) == 1, path  # the line, once per page that counts
            assert BANNER in lines[0], path
    assert counted >= len(SM.FACTS)  # the report, every fact, its trades, the days


def test_every_counting_page_says_the_line_once(client):
    pages = _global_record(client)
    for path, html in pages.items():
        assert len(UNIT_LINE.findall(html)) == 1, path
        assert BANNER in html, path


def test_the_count_test_reads_a_count_in_trades():
    """The scan above would see a count left in trades, in a sentence, a label or a cell."""
    for said in (
        "<p>3 trades</p>",
        "<p><span>1</span> trade</p>",
        '<p><span class="num">5</span> same-day trades made money</p>',
        "<p>One trade: +₹1</p>",
        '<a aria-label="7 trades: open the trades behind it">7</a>',
    ):
        assert _counts_in_trades(f"<main>{said}</main>"), said
    for said in (
        "<p>3 contract-days</p>",
        "<p>The trades behind this</p>",
        "<p>A Trade History file</p>",
        "<td>3</td><td>Trades with a risk figure</td>",
        "<p>How much you're willing to lose on one trade</p>",
    ):
        assert not _counts_in_trades(f"<main>{said}</main>"), said


def test_the_figures_that_need_single_trades_are_left_out_with_the_line(client):
    pages = _global_record(client)
    for key in SF.SINGLE_TRADE_KEYS:
        html = pages[f"/mirror/fact/{key}"]
        assert 'data-state="single-trades"' in html, key
        assert BANNER in html, key
    numbers = _text(pages["/numbers"])
    assert "When you trade" not in numbers and "Your first 30 minutes" not in numbers
    math = _text(pages["/mirror/fact/math"])
    assert "were open a median of" not in math  # holding time
    assert "Longest losing run" not in " ".join(  # no day is flagged with a losing run
        _text(pages[p]) for p in ("/", "/journals")
    )


def test_rupees_by_day_book_and_month_are_read_as_usual(client):
    pages = _global_record(client)
    for key in ("worst-days", "money", "charges", "next-day", "busiest"):
        assert 'data-state="single-trades"' not in pages[f"/mirror/fact/{key}"], key
    assert "−₹966" in _text(pages["/mirror/day/2026-04-06"])  # the fixture's day, as before


# His own words, each with "trades" in it, made up for the test.
NOTE = "Took 4 trades before 10, then stopped. Fewer trades tomorrow."
ANSWER = "Chased it: 3 trades in a row on the same strike"


def test_his_own_words_print_exactly_as_he_wrote_them(client):
    """A contract-day record never rewrites what he wrote: his note on a day, his answer on a
    trade, and the words of a rule he set say "trades" exactly as he put it."""
    assert upload(client, content=fixture.build(), name="g.csv").status_code == 303
    # load_for makes the record's unit current; counting puts this thread's back after it.
    with units.counting(units.TRADE), make_session(client.app.state.engine) as sess:
        # A Journal for each line of the record, whatever unit his settings would choose.
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id.desc())).first()
        assert trader is not None
        trips, imp = loader.load_for(sess, trader)
        assert imp is not None and outcomes.unit_of(imp.adapter_id) is units.CONTRACT_DAY
        gen.generate(
            sess,
            trader=trader,
            imp=imp,
            trips=trips,
            preference=s_v1.JournalUnit.PER_N_TRIPS,
            preference_n=1,
        )
        sess.commit()
        journal = sess.scalars(
            select(m.Journal).where(m.Journal.import_id == imp.id).order_by(m.Journal.id)
        ).first()
        assert journal is not None
        trip = json.loads(journal.trip_ids)[0]
        fl.record(sess, journal=journal, field="note", value=NOTE, trip_id=None)
        fl.record(sess, journal=journal, field="rationale", value=ANSWER, trip_id=trip)
        sess.commit()
        journal_id = journal.id
    set_rule = client.post(
        "/rules/set",
        data={"factor": "most_trades", "value": "3", "csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert set_rule.status_code == 303
    day = client.get(f"/journals/{journal_id}?then=day").text  # the day open (1390)
    assert BANNER in day  # the record counts contract-days, and says so
    assert NOTE in day and ANSWER in day
    rules = client.get("/rules").text
    assert BANNER in rules
    assert "At most 3 trades in a day" in rules  # his rule, in its own words


def _trade_history() -> bytes:
    """A made-up Dhan Trade History file: six NIFTY option round trips on two days, with times."""
    rows = [TRADE_HEADER]
    for day, start in (("2026-04-06", 10), ("2026-04-08", 11)):
        for i, (buy, sell) in enumerate(((100, 112), (110, 96), (90, 101))):
            for side, minute, price in (("BUY", 0, buy), ("SELL", 20, sell)):
                rows.append(
                    f"{day},{start + i}:{minute:02d}:00,NIFTY 30 APR 24000 CALL,{side},INTRADAY,"
                    f"NSE,Derivative,65,{price}.00,{price * 65}.00,Traded"
                )
    return ("\n".join(rows) + "\n").encode()


@pytest.fixture
def trade_history(client) -> dict[str, str]:
    response = upload(client, content=_trade_history(), name="TRADE_HISTORY_CSV_made_up.csv")
    assert response.status_code == 303, response.text[:400]
    paths = ["/mirror", "/", "/numbers", "/journals", "/mirror/day/2026-04-06"]
    paths += [f"/mirror/fact/{key}" for key in SM.FACTS]
    pages = {path: client.get(path) for path in paths}
    assert all(page.status_code == 200 for page in pages.values())
    return {path: page.text for path, page in pages.items()}


def test_a_trade_history_record_is_unchanged(trade_history):
    for path, html in trade_history.items():
        assert "unit-line" not in html, path
        assert "contract-day" not in html, path
        assert 'data-state="single-trades"' not in html, path
    assert TRADE_WORD.search(_text(trade_history["/mirror"]))
    assert "When you trade" in _text(trade_history["/numbers"])  # time of day, as before


# Both Dhan files read as one record (dhan_joined). The ruling on 1317 counted contract-days
# over the whole record when one day came only from Global; 1456's gate narrows it: only those
# days are contract-days, named once in one line, and the record counts trades.


def _upload_both(client, trade_text: str, global_text: str):
    return client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[
            ("file", ("TRADE_HISTORY_CSV_made_up.csv", trade_text.encode(), "text/csv")),
            ("file", ("global-transactions.csv", global_text.encode(), "text/csv")),
        ],
        follow_redirects=False,
    )


def _current_unit(client) -> units.Unit:
    with units.counting(units.TRADE), make_session(client.app.state.engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id.desc())).first()
        assert trader is not None
        _trips, imp = loader.load_for(sess, trader)
        assert imp is not None and imp.adapter_id == "dhan_joined_v1"
        return outcomes.unit_of(imp)


def test_a_joined_record_with_global_only_days_names_them_once(client):
    response = _upload_both(client, joined.TRADE_TEXT, joined.GLOBAL_TEXT)
    assert response.status_code == 303, response.text[:400]
    # Day B (7 Apr) is only in Global, and day D (9 Apr) is the carried position's close, read
    # from Global: 2 of the record's 4 days.
    unit = _current_unit(client)
    assert unit.many == "trades"
    assert unit.days == 2
    pages = _pages(client)
    for path in OTHER_COUNTING_PAGES:
        page = client.get(path)
        assert page.status_code == 200, path
        pages[path] = page.text
    for path, html in pages.items():
        lines = UNIT_LINE.findall(html)
        assert len(lines) == 1, path  # the line, once on every page that counts
        assert "2</span> days come from your Global Transactions file" in lines[0], path
        assert LINE not in html, path


def _covering_global() -> str:
    """Global Transactions rows for the Trade History file's own two days, made up: every one
    is set aside, because the Trade History file has that day."""
    rows = [
        (f"{day} Apr 2026 00:00:00", "OPT NIFTY 30 Apr 2026 24000 CE", "NSE", bill, "195",
         "19500.00", "195", "20085.00", "15.00", "2.70", "6.00", "0.03", "0.27", "6.00", "0.00",
         "555.00")
        for day, bill in (("06", "800011"), ("08", "800012"))
    ]  # fmt: skip
    return pl.text_of(joined.global_file(rows).encode())


CSRF_VALUE = re.compile(r'((?:name="csrf_token"\s+value|name="csrf-token"\s+content)=")[^"]+"')


def _same_but_token(html: str) -> str:
    """The page with its form token blanked: a per-session secret, not anything it says."""
    return CSRF_VALUE.sub(r'\1"', html)


def test_a_joined_record_whose_global_days_are_all_covered_renders_like_trade_history(
    trade_history, tmp_path, monkeypatch
):
    monkeypatch.setenv("SCOPE_DB", f"sqlite:///{tmp_path / 'joined.db'}")
    monkeypatch.setenv("SCOPE_FILES", str(tmp_path / "joined-files"))
    joined_engine = upload_engine()
    other = upload_client(joined_engine)
    response = _upload_both(other, _trade_history().decode(), _covering_global())
    assert response.status_code == 303, response.text[:400]
    assert _current_unit(other) is units.TRADE
    # Each covered day's Global row states 15.00 + 2.70 + 6.00 + 0.03 + 0.27 + 6.00 + 0.00 =
    # 30.00, kept for that day's three trips: 60.00 over the two days.
    with make_session(joined_engine) as sess:
        fees = sess.scalars(select(m.Trip.fees)).all()
    assert sum(fees) == 60
    for path in trade_history:
        page = other.get(path)
        assert page.status_code == 200, path
        if path == "/mirror/fact/unread":
            # What we read lists the file's own rows, and the joined file has three more, each
            # set aside with its reason: the two covered days and Dhan's line under its table.
            # The kind of each is said under the figure, as on the import check.
            assert "<dt>Rows set aside</dt><dd>3 rows<" in page.text
            continue
        # Every page counts trades, as the Trade History record's do. Not byte for byte: a
        # covered day keeps its Global row's charges (Dhan's own, 30.00 a day here), where the
        # Trade History file alone is charged from the rate table, so the net figures differ.
        assert "unit-line" not in page.text, path
        assert "contract-day" not in page.text, path
        assert 'data-state="single-trades"' not in page.text, path
    assert TRADE_WORD.search(_text(other.get("/mirror").text))
    assert "When you trade" in _text(other.get("/numbers").text)
