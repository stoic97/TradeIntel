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
    menu = _menu(_two_brokers(client).get("/journals/catch-up").text)
    assert f'<a href="{PAGE}">{ALL_MY_BROKERS}</a>' in menu


def test_with_one_broker_there_is_no_entry_and_the_page_sends_him_to_his_review(client, engine):
    him = _dhan(client)
    assert ALL_MY_BROKERS not in _text(_menu(him.get("/journals/catch-up").text))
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
    # Each broker's same-day trades' books: Zerodha's BANKNIFTY option, held overnight, is on the
    # held line, not in a book.
    expected = {
        f"{name} · {mx.trade_book(t)}"
        for name, trips in records.items()
        for t in all_brokers.ab.counted_of(trips)
    }
    assert "Zerodha · BANKNIFTY options" not in expected
    assert set(html_lib.unescape(r) for r in rows) == expected
    assert all(re.match(r"^(Dhan|Zerodha) · ", html_lib.unescape(r)) for r in rows)


def _rupees(text: str) -> Decimal:
    return Decimal(text.replace("₹", "").replace(",", "").replace("−", "-"))


def _own_days(page: str) -> dict[str, Decimal]:
    """Each day's result as his own review prints it: Your numbers' calendar, "as numbers"."""
    table = re.search(
        r"<caption>Every day you closed a trade[^<]*</caption>.*?</table>", page, re.S
    )
    assert table, "his own review prints each day"
    rows = re.findall(r"<tr>(.*?)</tr>", table.group(0), flags=re.S)[1:]
    cells = [[_text(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)] for r in rows]
    return {day: _rupees(result) for day, _, result in cells}


def _combined_days(page: str) -> dict[str, Decimal]:
    table = re.search(r'id="all-brokers-days".*?</table>', page, flags=re.S)
    assert table
    rows = re.findall(r"<tr><th scope=\"row\">(.*?)</th>.*?</tr>", table.group(0), flags=re.S)
    results = re.findall(r"<tr><th.*?<td[^>]*>.*?</td><td[^>]*>(.*?)</td></tr>", table.group(0))
    return {_text(d): _rupees(_text(r)) for d, r in zip(rows, results, strict=True)}


def test_a_day_on_the_page_is_the_sum_of_each_brokers_own_day_with_one_held_overnight(
    client, engine
):
    """Gate 2 against gate 3: each broker's own day, as its own review prints it, added, is the
    page's day, while Zerodha holds a BANKNIFTY option overnight (10 to 11 Nov). Its own review
    counts its same-day trades and says the held one apart; so does the page."""
    own: list[dict[str, Decimal]] = []
    _dhan(client)
    own.append(_own_days(client.get("/numbers").text))  # Dhan's record is his review's now
    assert upload(client, content=ZERODHA_FILE, name="zerodha.csv").status_code in (200, 303)
    zerodha = client.get("/numbers").text  # and now Zerodha's
    own.append(_own_days(zerodha))
    assert "Held past the day: 1 position" in _text(zerodha), "Zerodha's own review holds one"
    added: dict[str, Decimal] = {}
    for days in own:
        for day, net in days.items():
            added[day] = added.get(day, Decimal(0)) + net
    assert "14 Oct 2026" in set(own[0]) & set(own[1]), "one day has both brokers' trades"
    page = client.get(PAGE).text
    assert _combined_days(page) == added
    assert not any("Nov" in day for day in added), "the held option is on no day"
    text = _text(page)
    assert "1 position held past the day is not counted here." in text


def test_the_held_count_is_each_brokers_own_added_and_none_when_nothing_is_held(client, engine):
    """The held line counts each broker's own held positions; with none held there is no line."""
    _two_brokers(client)
    records = _own_records(engine)
    same_day_only = {
        name: tuple(t for t in trips if t.closed_same_day) for name, trips in records.items()
    }
    review = all_brokers.build(
        [all_brokers.ab.BrokerRecord(key=n.lower(), name=n, trips=t) for n, t in records.items()]
    )
    assert review.held == sum(len(mx.held_past_day(list(t)).trips) for t in records.values()) == 1
    none_held = all_brokers.build(
        [
            all_brokers.ab.BrokerRecord(key=n.lower(), name=n, trips=t)
            for n, t in same_day_only.items()
        ]
    )
    assert none_held.held == 0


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
