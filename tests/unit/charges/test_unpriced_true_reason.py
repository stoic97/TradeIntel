"""TICKET-1326: every trade Scope's rate table can't price is said with its true reason.

Found while building 1325: for a 2026 BSE share trade, /mirror said "1 trade is before 01 Oct
2024, so its charges aren't included". That was untrue. The rate table has no row for BSE
shares. The reason is now decided once, by the pricing step (``compute.trip_charges``), stored
with the trade's charges row, and read back by every page. No page infers it from the date.

Gate:
1. Every unpriced trade is said with its true reason: before the rate table's start date, no
   rate for its segment or exchange, or no rate for its instrument. One line per reason, with
   its count.
2. Made-up records for each reason, including a 2026 BSE share and a 2023 NSE option.
3. New words get D9 on this ticket.

Every record here is made up. The words are typed here, never read back from the program, and
the counts are worked by hand from the rows beside them.
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from services.production.api import charges_words
from services.production.charges import compute
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import CSRF
from tests.helpers.upload import upload, upload_client, upload_engine

IST = ZoneInfo("Asia/Kolkata")
HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
NAME = "tradebook_reasons.csv"

# A priced trade, so the charges are worked out and home carries its charges lines.
PRICED = [
    "2026-10-14,09:20:01,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
    "2026-10-14,10:11:30,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,52.15,5215.00,Traded",
]
# The next week's priced trade: it completes the day before it, so that day has its Journal.
PRICED_LATER = [
    "2026-10-21,09:20:01,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
    "2026-10-21,10:11:30,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,52.15,5215.00,Traded",
]
# A 2026 BSE share, bought and sold the same day: the rate table has rows for NSE shares only.
BSE_SHARE = [
    "2026-10-14,11:00:00,WIDGETCO,BUY,INTRADAY,BSE,Equity,10,100.00,1000.00,Traded",
    "2026-10-14,11:30:00,WIDGETCO,SELL,INTRADAY,BSE,Equity,10,101.00,1010.00,Traded",
]
# A second 2026 BSE share trade, the next day.
BSE_SHARE_AGAIN = [
    "2026-10-15,11:00:00,WIDGETCO,BUY,INTRADAY,BSE,Equity,10,100.00,1000.00,Traded",
    "2026-10-15,11:30:00,WIDGETCO,SELL,INTRADAY,BSE,Equity,10,102.00,1020.00,Traded",
]
# A 2023 NSE option: NSE options have rates, from 1 Oct 2024; this one is before then.
NSE_OPTION_2023 = [
    "2023-12-20,10:00:00,NIFTY 28 DEC 21000 CALL,BUY,INTRADAY,NSE,Derivative,50,100.00,5000.00,Traded",
    "2023-12-20,10:30:00,NIFTY 28 DEC 21000 CALL,SELL,INTRADAY,NSE,Derivative,50,110.00,5500.00,Traded",
]
# A 2026 option on a BSE share: the table's BSE option rows are for SENSEX and BANKEX options
# only (rates.yaml rows 34 and 38: "SENSEX 50 and stock options ... are not this row").
BSE_STOCK_OPTION = [
    "2026-10-15,10:00:00,WIDGETCO 29 OCT 100 CALL,BUY,INTRADAY,BSE,Derivative,100,5.00,500.00,Traded",
    "2026-10-15,10:30:00,WIDGETCO 29 OCT 100 CALL,SELL,INTRADAY,BSE,Derivative,100,6.00,600.00,Traded",
]
# A 2026 SENSEX option: the BSE option rows are for it, so it is priced.
SENSEX_OPTION = [
    "2026-10-15,11:00:00,SENSEX 22 OCT 82000 CALL,BUY,INTRADAY,BSE,Derivative,20,200.00,4000.00,Traded",
    "2026-10-15,11:30:00,SENSEX 22 OCT 82000 CALL,SELL,INTRADAY,BSE,Derivative,20,210.00,4200.00,Traded",
]

# The words, typed by hand. The first two are the earlier ticket's (pending D9 there).
BEFORE_ONE = (
    "1 trade was opened before 01 Oct 2024, so its charges aren't included: the rates start "
    "that day."
)
SEGMENT_ONE = (
    "1 trade's charges aren't included: the rate table has no rate for its segment on its exchange."
)
SEGMENT_TWO = (
    "2 trades' charges aren't included: the rate table has no rate for their segment on their "
    "exchange."
)
INSTRUMENT_ONE = "1 trade's charges aren't included: the rate table has no rate for its instrument."
INSTRUMENT_TWO = (
    "2 trades' charges aren't included: the rate table has no rate for their instruments."
)
BROKER_ONE = "1 trade's charges aren't included: Scope has no brokerage plan for its broker."
BROKER_TWO = "2 trades' charges aren't included: Scope has no brokerage plan for their brokers."
UNSAID_ONE = "1 trade's charges aren't included: the rate table can't price it."
UNSAID_TWO = "2 trades' charges aren't included: the rate table can't price them."
UNTRUE_DATE = "before 01 Oct 2024"


def _file(*trades: list[str]) -> bytes:
    return ("\n".join([HEADER, *(row for trade in trades for row in trade)]) + "\n").encode()


def _readable(html: str) -> str:
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    text = htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", main).split()))
    return re.sub(r" ([,.;:'])", r"\1", text)


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def _home(client, content: bytes) -> str:
    response = upload(client, content=content, name=NAME)
    assert response.status_code in (302, 303), response.text[:300]
    page = client.get("/mirror")
    assert page.status_code == 200
    return _readable(page.text)


# ---------- the pricing step decides the reason, once ----------


def _priced(**kw) -> compute.TripCharges:
    trade = {
        "broker": "dhan",
        "direction": "LONG",
        "quantity": 10,
        "entry_price": Decimal("100"),
        "exit_price": Decimal("101"),
    }
    trade.update(kw)
    return compute.trip_charges(**trade)


def _on(day: str, hour: int = 11) -> datetime:
    return datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=IST)


def test_a_2026_bse_share_has_no_rate_for_its_segment():
    got = _priced(
        exchange="BSE", segment="EQ", entry_ts=_on("2026-10-14"), exit_ts=_on("2026-10-14", 12)
    )
    assert not got.covered
    assert got.why == "segment"


def test_a_2023_nse_option_is_before_the_rate_table_starts():
    got = _priced(
        exchange="NSE",
        segment="OPT",
        symbol="NIFTY",
        entry_ts=_on("2023-12-20"),
        exit_ts=_on("2023-12-20", 12),
    )
    assert not got.covered
    assert got.why == "before_table"


def test_a_2026_bse_stock_option_has_no_rate_for_its_instrument():
    got = _priced(
        exchange="BSE",
        segment="OPT",
        symbol="WIDGETCO",
        entry_ts=_on("2026-10-15"),
        exit_ts=_on("2026-10-15", 12),
    )
    assert not got.covered
    assert got.why == "instrument"


def test_a_2026_sensex_option_is_priced():
    got = _priced(
        exchange="BSE",
        segment="OPT",
        symbol="SENSEX",
        entry_ts=_on("2026-10-15"),
        exit_ts=_on("2026-10-15", 12),
    )
    assert got.covered
    assert got.why is None


def test_a_broker_scope_has_no_plan_for_says_so():
    got = _priced(
        broker="widgetbroker",
        exchange="NSE",
        segment="FUT",
        entry_ts=_on("2026-10-14"),
        exit_ts=_on("2026-10-14", 12),
    )
    assert not got.covered
    assert got.why == "broker"


def test_a_2023_bse_share_is_said_by_its_segment_which_no_date_would_price():
    """Proposed: both are true, and the segment is the one no later date would mend."""
    got = _priced(
        exchange="BSE", segment="EQ", entry_ts=_on("2023-12-20"), exit_ts=_on("2023-12-20", 12)
    )
    assert got.why == "segment"


# ---------- the reason is stored with the trade, as the pricing step gave it ----------


def test_each_unpriced_trade_stores_the_reason_the_pricing_step_gave(client, engine):
    upload(client, content=_file(PRICED, BSE_SHARE, NSE_OPTION_2023, BSE_STOCK_OPTION), name=NAME)
    with make_session(engine) as sess:
        stored = {
            (trip.exchange, trip.segment, trip.symbol, charge.component)
            for charge, trip in sess.execute(
                select(m.TripCharge, m.Trip)
                .join(m.Trip, m.Trip.id == m.TripCharge.trip_row_id)
                .where(m.TripCharge.source == "not_priced")
            )
        }
    assert stored == {
        ("BSE", "EQ", "WIDGETCO", "segment"),
        ("NSE", "OPT", "NIFTY", "before_table"),
        ("BSE", "OPT", "WIDGETCO", "instrument"),
    }


def test_the_record_counts_each_reason_in_the_tables_order(client, engine):
    upload(
        client,
        content=_file(PRICED, BSE_SHARE, BSE_SHARE_AGAIN, NSE_OPTION_2023, BSE_STOCK_OPTION),
        name=NAME,
    )
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        # by hand: one 2023 option, two BSE share trades, one BSE stock option
        assert charge_record.not_priced_reasons(sess, imp) == (
            ("before_table", 1),
            ("segment", 2),
            ("instrument", 1),
        )
        assert charge_record.not_priced_count(sess, imp) == 4


# ---------- /mirror says each reason truly, one line each, with its count ----------


def test_a_2026_bse_share_is_said_by_its_segment_never_by_the_date(client):
    page = _home(client, _file(PRICED, BSE_SHARE))
    assert SEGMENT_ONE in page
    assert UNTRUE_DATE not in page


def test_two_bse_share_trades_are_counted_in_the_plural(client):
    page = _home(client, _file(PRICED, BSE_SHARE, BSE_SHARE_AGAIN))
    assert SEGMENT_TWO in page
    assert UNTRUE_DATE not in page


def test_a_2023_nse_option_is_said_to_be_before_the_table(client):
    page = _home(client, _file(PRICED, NSE_OPTION_2023))
    assert BEFORE_ONE in page
    assert "segment" not in page


def test_a_bse_stock_option_is_said_by_its_instrument(client):
    page = _home(client, _file(PRICED, BSE_STOCK_OPTION))
    assert INSTRUMENT_ONE in page
    assert UNTRUE_DATE not in page


def test_a_sensex_option_is_priced_and_said_nothing_of(client):
    page = _home(client, _file(PRICED, SENSEX_OPTION))
    assert "charges aren't included" not in page


def test_every_reason_has_its_own_line_once_in_the_tables_order(client):
    page = _home(
        client, _file(PRICED, BSE_SHARE, BSE_SHARE_AGAIN, NSE_OPTION_2023, BSE_STOCK_OPTION)
    )
    for line in (BEFORE_ONE, SEGMENT_TWO, INSTRUMENT_ONE):
        assert page.count(line) == 1, line
    assert page.index(BEFORE_ONE) < page.index(SEGMENT_TWO) < page.index(INSTRUMENT_ONE)


def test_each_reason_is_its_own_paragraph_with_its_count_through_figure(client):
    upload(client, content=_file(PRICED, BSE_SHARE, BSE_SHARE_AGAIN, NSE_OPTION_2023), name=NAME)
    html = client.get("/mirror").text
    lines = re.findall(r'<p class="gross-line">(.*?)</p>', html, re.S)
    said = [line for line in lines if "aren" in line and "included" in line]
    assert len(said) == 2, said  # before the table, and the segment: one each
    assert any('<span class="num">2</span>' in line for line in said)


# ---------- the Journal says the same, from the same stored reason ----------


def _day_journal_page(client, engine, day: str) -> str:
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        trader = sess.get(m.Trader, imp.trader_id)
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=s.JournalUnit.DAY)
        sess.commit()
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day, m.Journal.period_end == day)
            .order_by(m.Journal.id.desc())
        ).first()
        assert journal is not None, day
        journal_id = journal.id
    page = client.get(f"/journals/{journal_id}")
    if "Do you remember this day?" in page.text:
        client.post(
            f"/journals/{journal_id}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(page.text).group(1)},
        )
    # TICKET-1390: the basis lines sit under the day's result, shown once the taps are skipped
    page = client.get(f"/journals/{journal_id}?then=day")
    assert page.status_code == 200
    return _readable(page.text)


def test_a_day_journal_with_a_bse_share_says_its_segment_never_the_date(client, engine):
    upload(client, content=_file(PRICED, BSE_SHARE, PRICED_LATER), name=NAME)
    page = _day_journal_page(client, engine, "2026-10-14")
    assert f"Result is net on 1 trade. {SEGMENT_ONE}" in page
    assert UNTRUE_DATE not in page


def test_the_journal_lines_one_per_reason_with_its_count():
    from services.production.charges.record import Basis

    basis = Basis(
        net=1,
        not_priced=(("before_table", 1), ("segment", 2), ("instrument", 2)),
        gross=0,
    )
    assert charges_words.basis_lines(basis, "gross") == [
        f"Result is net on 1 trade. {BEFORE_ONE} {SEGMENT_TWO} {INSTRUMENT_TWO}"
    ]


# ---------- every reason's words, and a record stored before the reason was kept ----------


@pytest.mark.parametrize(
    ("why", "one", "two"),
    [
        ("segment", SEGMENT_ONE, SEGMENT_TWO),
        ("instrument", INSTRUMENT_ONE, INSTRUMENT_TWO),
        ("broker", BROKER_ONE, BROKER_TWO),
        ("unsaid", UNSAID_ONE, UNSAID_TWO),
    ],
)
def test_each_reason_reads_as_typed(why, one, two):
    assert charges_words.not_priced_line(why, 1, "01 Oct 2024") == one
    assert charges_words.not_priced_line(why, 2, "01 Oct 2024") == two


def test_a_reason_never_says_the_date_unless_it_is_the_date():
    for why in ("segment", "instrument", "broker"):
        for n in (1, 2):
            assert "Oct" not in charges_words.not_priced_line(why, n, "01 Oct 2024")
