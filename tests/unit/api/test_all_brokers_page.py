"""TICKET-1289 gates 2 and 3: the "All my brokers" review, from the broker chip's Manage menu.

A trader with two brokers' records (Dhan connected, a Zerodha file uploaded) is offered "All my
brokers" in the Manage menu. Its page names every book by its broker, sums each day across both,
and keeps each broker's own review as it was. With one broker's record there is no entry, and the
page sends him to his own review. All of it is made-up data: a fake Dhan answers, and the Zerodha
file is the committed synthetic fixture.
"""

from __future__ import annotations

import html as html_lib
import re
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from services.production.api import all_brokers
from services.production.ctr.adapters import units
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

ZERODHA_HEADER = Path("data/fixtures/zerodha_tradebook_sample.csv").read_text().splitlines()[0]
# Made up: a NIFTY option on the fake Dhan's day (14 Oct 2026), so one day has both brokers, and
# a BANKNIFTY option the next month, in the committed Zerodha fixture's layout.
ZERODHA_FILE = (
    "\n".join(
        [
            ZERODHA_HEADER,
            "NIFTY26OCT24000CE,,2026-10-14,NFO,FO,,buy,false,65,100.00,41000001,1110000000000001,"
            "2026-10-14T11:00:00,2026-10-27",
            "NIFTY26OCT24000CE,,2026-10-14,NFO,FO,,sell,false,65,104.00,41000002,1110000000000002,"
            "2026-10-14T12:30:00,2026-10-27",
            "BANKNIFTY26NOV52000PE,,2026-11-10,NFO,FO,,buy,false,30,170.00,41000003,1110000000000003,"
            "2026-11-10T11:00:00,2026-11-24",
            "BANKNIFTY26NOV52000PE,,2026-11-11,NFO,FO,,sell,false,30,155.00,41000004,1110000000000004,"
            "2026-11-11T14:00:00,2026-11-24",
        ]
    ).encode()
    + b"\n"
)
CLIENT_ID = "1000000001"
ALL_MY_BROKERS = "All my brokers"  # D9-signed on the ticket (comments 18578 and 18579)
PAGE = "/mirror/all-brokers"


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _menu(html: str) -> str:
    found = re.search(r'<details class="account-chip__manage".*?</details>', html, flags=re.S)
    return found.group(0) if found else ""


def _dhan(client):
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": CLIENT_ID,
            "token": made_up_token(CLIENT_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    assert client.get(answer.headers["location"]).status_code == 200
    return client


def _two_brokers(client):
    _dhan(client)
    assert upload(client, content=ZERODHA_FILE, name="zerodha.csv").status_code in (200, 303)
    return client


def _own_records(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        return {r.name: r.trips for r in all_brokers.records_for(sess, trader)}


def test_with_two_brokers_the_menu_offers_all_my_brokers(client, engine):
    menu = _menu(_two_brokers(client).get("/journals").text)
    assert f'<a href="{PAGE}">{ALL_MY_BROKERS}</a>' in menu


def test_with_one_broker_there_is_no_entry_and_the_page_sends_him_to_his_review(client, engine):
    him = _dhan(client)
    assert ALL_MY_BROKERS not in _text(_menu(him.get("/journals").text))
    answer = him.get(PAGE, follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/mirror"


def test_the_page_is_for_a_signed_in_trader_only(client):
    client.cookies.clear()
    answer = client.get(PAGE, follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/login"


def test_the_review_is_both_brokers_records_and_every_book_names_its_broker(client, engine):
    page = _two_brokers(client).get(PAGE)
    assert page.status_code == 200
    records = _own_records(engine)
    assert set(records) == {"Dhan", "Zerodha"} and all(records.values())
    books = re.search(r'id="all-brokers-books".*?</table>', page.text, flags=re.S)
    assert books
    rows = re.findall(r'<th scope="row">([^<]+)</th>', books.group(0))
    expected = {f"{name} · {mx.trade_book(t)}" for name, trips in records.items() for t in trips}
    assert set(html_lib.unescape(r) for r in rows) == expected
    assert all(re.match(r"^(Dhan|Zerodha) · ", html_lib.unescape(r)) for r in rows)


def test_a_day_on_the_page_is_the_sum_of_each_brokers_own_day(client, engine):
    """Gate 2 against gate 3: each broker's own figures, added, are what the page is built from."""
    _two_brokers(client)
    records = _own_records(engine)
    days_of = [{t.trading_day for t in trips} for trips in records.values()]
    assert "2026-10-14" in set.intersection(*days_of), "one day has both brokers' trades"
    per_day: dict[str, Decimal] = {}
    for trips in records.values():
        for d in mx.daily_series(list(trips)):
            per_day[d.trading_day] = per_day.get(d.trading_day, Decimal(0)) + d.net
    review = all_brokers.build(
        [
            all_brokers.ab.BrokerRecord(key=name.lower(), name=name, trips=trips)
            for name, trips in records.items()
        ]
    )
    assert {d.trading_day: d.net for d in review.days} == per_day
    assert review.whole == sum(per_day.values(), Decimal(0))


def test_each_brokers_own_review_stays_as_it_was(client, engine):
    """Gate 3: the combined review is an addition. His own review reads the same record, the same
    way, before and after the combined page is drawn."""
    him = _two_brokers(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        before, imp = loader.load_for(sess, trader)
    own_before = him.get("/mirror")
    assert him.get(PAGE).status_code == 200
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        after, imp_after = loader.load_for(sess, trader)
    assert (imp_after.id, after) == (imp.id, before)
    assert him.get("/mirror").text == own_before.text


def test_the_page_counts_in_its_records_unit(client, engine):
    """Every count on the page says its unit: trades where both brokers' files give trades."""
    text = _text(_two_brokers(client).get(PAGE).text)
    assert re.search(r"Dhan: \d+ trades?, ", text) and re.search(r"Zerodha: \d+ trades?, ", text)
    assert "contract-day" not in text


def test_a_record_of_contract_days_makes_the_page_count_contract_days(monkeypatch):
    """Where any broker's file gives one line per contract per day (Dhan's Global Transactions
    file), the page's counts are said in contract-days, and the layout says why once."""
    imps = [SimpleNamespace(adapter_id="zerodha_tradebook_v1")]
    monkeypatch.setattr(all_brokers, "_readings", lambda sess, trader: [(None, i) for i in imps])
    assert all_brokers.unit_for(None, None) is units.TRADE
    imps.append(SimpleNamespace(adapter_id="dhan_global_v1"))
    assert all_brokers.unit_for(None, None) is units.CONTRACT_DAY
