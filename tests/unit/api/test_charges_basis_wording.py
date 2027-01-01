"""TICKET-1205: a page says its figures' basis once, and truly.

Gate (approved by rikk, as founder, 13 Dec 2026):
1. A Journal page never says both "Every figure here is gross..." and "Result is net." Each
   figure's basis is said once and is true for it. A day mixing trades with and without charges
   says how many of each.
2. The record page's note on early trades says plainly that their charges aren't included,
   because the rate table starts later.
3. Rendered: a Journal where every trade has charges, one where none do, a mixed one; and the
   record page with trades before and after the rate table's start.
4. No figure changes.

Synthetic Dhan rows through the real upload route: WIDGETOIL options on 30 Sep 2024 (before the
rate table starts on 1 Oct 2024, so not priced) and on 1 and 2 Oct 2024 (charges calculated).
The words below are typed here, never read back from the program.
"""

from __future__ import annotations

import html as htmllib
import re

import pytest
from sqlalchemy import select

from services.production.api import charges_words
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine
from tests.helpers.upload import upload, upload_client, upload_engine

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
NAME = "tradebook_basis.csv"
BEFORE, FIRST, SECOND = "2024-09-30", "2024-10-01", "2024-10-02"
LATER = "2024-10-08"  # the next week: it completes the days and the week before it

GROSS = "Every figure here is gross: your export carries no charges."
NET = "Result is net."
OLD_GROSS_CLAUSE = "Result is gross — your export carries no charges"
OLD_NOTE = "no charges counted"
ONE_BEFORE = (
    "1 trade was opened before 01 Oct 2024, so its charges aren't included: the rates start "
    "that day."
)
TWO_BEFORE = (
    "2 trades were opened before 01 Oct 2024, so their charges aren't included: the rates "
    "start that day."
)


def _round_trip(day: str, hour: int) -> list[str]:
    contract = "WIDGETOIL 17 OCT 6950 CALL"
    return [
        f"{day},{hour:02d}:00:00,{contract},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
        f"{day},{hour:02d}:30:00,{contract},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    ]


def _file(*days: str) -> bytes:
    rows = [row for i, day in enumerate(days) for row in _round_trip(day, 10 + i % 4)]
    return ("\n".join([HEADER, *rows]) + "\n").encode()


FILE = _file(BEFORE, FIRST, SECOND, LATER)


def _readable(html: str) -> str:
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    text = htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", main).split()))
    return re.sub(r" ([,.;:])", r"\1", text)


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def _uploaded(client, content: bytes = FILE) -> None:
    response = upload(client, content=content, name=NAME)
    assert response.status_code in (302, 303), response.text[:300]


def _written(engine, unit: s.JournalUnit) -> None:
    """His Journals, written as the Journal job writes them (an upload writes none itself)."""
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        trader = sess.get(m.Trader, imp.trader_id)
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips, preference=unit)
        sess.commit()


def _day_journal(engine, day: str) -> int:
    _written(engine, s.JournalUnit.DAY)
    with make_session(engine) as sess:
        found = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == day, m.Journal.period_end == day)
            .order_by(m.Journal.id.desc())
        ).first()
        assert found is not None, day
        return found.id


def _week_journal(engine) -> int:
    _written(engine, s.JournalUnit.WEEK)
    with make_session(engine) as sess:
        return (
            sess.scalars(
                select(m.Journal)
                .where(m.Journal.unit == s.JournalUnit.WEEK)
                .order_by(m.Journal.id.desc())
            )
            .first()
            .id
        )


def _page(client, journal_id: int) -> str:
    """The Journal as read; an old day asks "Do you remember this day?" first, and he says yes."""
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


def _said_once_and_never_both(page: str) -> None:
    assert not (GROSS in page and NET in page), page
    assert OLD_GROSS_CLAUSE not in page
    for line in (GROSS, NET, ONE_BEFORE, TWO_BEFORE):
        assert page.count(line) <= 1, line


# ---------- Gate 1 and 3: the Journal ----------


def test_a_day_where_every_trade_has_charges_says_net_only(client, engine):
    _uploaded(client)
    page = _page(client, _day_journal(engine, FIRST))
    assert "made money · after charges" in page  # beside the day's net (1390)
    assert GROSS not in page
    assert "before 01 Oct 2024" not in page
    _said_once_and_never_both(page)


def test_a_day_before_the_rate_table_says_why_it_has_no_charges_and_never_net(client, engine):
    _uploaded(client)
    page = _page(client, _day_journal(engine, BEFORE))
    assert ONE_BEFORE in page
    assert "Result is net" not in page
    assert GROSS not in page
    _said_once_and_never_both(page)


def test_a_mixed_journal_says_how_many_of_each(client, engine):
    """30 Sep 2024 was a Monday: his week holds the trade before the table and the two after."""
    _uploaded(client)
    page = _page(client, _week_journal(engine))
    assert f"Result is net on 2 trades. {ONE_BEFORE}" in page
    assert NET not in page
    assert GROSS not in page
    _said_once_and_never_both(page)


def test_a_mixed_journal_with_two_before_counts_in_the_plural(client, engine):
    _uploaded(client, _file(BEFORE, BEFORE, FIRST, LATER))
    page = _page(client, _week_journal(engine))
    assert f"Result is net on 1 trade. {TWO_BEFORE}" in page
    _said_once_and_never_both(page)


@pytest.fixture()
def gross_engine():
    return journals_engine()


@pytest.fixture()
def gross_client(gross_engine):
    return journals_client(gross_engine)


def test_a_day_where_no_trade_has_charges_says_gross_once_and_never_net(gross_engine, gross_client):
    day = next(j for j in _journals(gross_engine) if j.period_start == j.period_end)
    page = _page(gross_client, day.id)
    assert page.count(GROSS) == 1
    assert "Result is net" not in page
    _said_once_and_never_both(page)


def test_a_mix_with_no_charges_in_the_export_counts_both():
    """Not reached by any upload today (an import is calculated or it is not); worded anyway."""
    from services.production.charges.record import Basis

    line = charges_words.basis_lines(Basis(net=3, not_priced=(), gross=1), GROSS)
    assert line == [
        (
            "Result is net on 3 trades. Result is gross on 1 trade: your export carries "
            "no charges for it."
        )
    ]
    assert charges_words.basis_lines(Basis(net=3, not_priced=(), gross=0), GROSS) == []
    assert charges_words.basis_lines(Basis(net=0, not_priced=(), gross=2), GROSS) == [GROSS]


# ---------- Gate 2 and 3: the record page ----------


def _home(client) -> str:
    page = client.get("/mirror")
    assert page.status_code == 200
    return _readable(page.text)


def test_the_record_page_says_plainly_the_early_trade_has_no_charges_included(client):
    _uploaded(client)
    page = _home(client)
    assert ONE_BEFORE in page
    assert OLD_NOTE not in page


def test_the_record_page_counts_two_early_trades_in_the_plural(client):
    _uploaded(client, _file(BEFORE, BEFORE, FIRST, LATER))
    page = _home(client)
    assert TWO_BEFORE in page
    assert OLD_NOTE not in page


def test_the_record_page_with_every_trade_after_the_table_says_nothing_of_it(client):
    _uploaded(client, _file(FIRST, SECOND))
    page = _home(client)
    assert "before 01 Oct 2024" not in page
    assert OLD_NOTE not in page
