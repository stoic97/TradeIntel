"""The challenge's calendar: whose days, the holidays ahead, and every count opening its trades.

A challenge counts the trading days of the exchange most of his trades are on, in the sessions he
trades. Days up to the bars' last day are read from the exchange's own bars; days after it from the
holiday list the exchange published, as far as that list goes, with MCX's partial holidays (morning
shut, evening open) kept apart. A day past the list is never assumed to be a trading day: the page
and Home say the calendar is not updated yet. Every count on the page opens exactly its trades.
The holidays are the exchanges' own (their circulars are named in the closures file); the trades
are the demo file's, which is made up.
"""

from __future__ import annotations

import html
import importlib
import json
import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api import formatting
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.rules import adherence as A
from services.production.rules import challenge as C
from services.shared.market import closures
from tests.helpers.form_token import token_for
from tests.helpers.upload import CSRF, sign_up

IST = ZoneInfo("Asia/Kolkata")
NOT_UPDATED = "Calendar not updated yet: days after {} are not counted until it is."


def calendars() -> dict:
    assert hasattr(closures, "calendars"), "closures has no calendars(): no announced days are read"
    return closures.calendars()


def days_from(after: date, n: int, is_open) -> list[date]:
    assert hasattr(C, "days_from"), (
        "challenge has no days_from(): a day the calendar can't speak for counts"
    )
    return C.days_from(after, n, is_open)


def at(day: str, hhmm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}:00").replace(tzinfo=IST)


# ---------- the calendar: announced days, partial days, and where it stops ----------


def test_a_known_holiday_ahead_is_skipped():
    nse = calendars()["NSE"]
    # Wed 23 Dec 2026: then Thu 24, Fri 25 is Christmas (NSE's 2026 circular), Mon 28, Tue 29.
    assert days_from(date(2026, 12, 23), 3, nse.is_open) == [
        date(2026, 12, 24),
        date(2026, 12, 28),
        date(2026, 12, 29),
    ]


def test_past_the_last_announced_day_no_day_is_assumed():
    # NSE and BSE have published 2027 (TICKET-1372); MCX has not, so its days still end with 2026.
    ends = {
        "NSE": (date(2027, 12, 31), date(2028, 1, 3)),
        "BSE": (date(2027, 12, 31), date(2028, 1, 3)),
        "MCX": (date(2026, 12, 31), date(2027, 1, 4)),
    }
    for exchange, (last, monday_after) in ends.items():
        cal = calendars()[exchange]
        assert cal.through == last, exchange
        assert cal.sources, f"{exchange}: no circular named for its days ahead"
        assert cal.is_open(last) is True, exchange
        assert cal.is_open(monday_after) is None, exchange
    # Ten days from Wed 23 Dec: only 24, 28, 29, 30 and 31 Dec can be dated.
    assert days_from(date(2026, 12, 23), 10, calendars()["MCX"].is_open) == [
        date(2026, 12, 24),
        date(2026, 12, 28),
        date(2026, 12, 29),
        date(2026, 12, 30),
        date(2026, 12, 31),
    ]
    # The same from Mon 27 Dec 2027 on NSE: only 28 to 31 Dec.
    assert days_from(date(2027, 12, 27), 10, calendars()["NSE"].is_open) == [
        date(2027, 12, 28),
        date(2027, 12, 29),
        date(2027, 12, 30),
        date(2027, 12, 31),
    ]


def test_an_mcx_evening_trader_counts_a_morning_only_holiday():
    mcx, nse = calendars()["MCX"], calendars()["NSE"]
    guru_nanak = date(2026, 11, 24)  # MCX: morning shut, evening open; NSE: shut
    assert mcx.is_open(guru_nanak, {"evening"}) is True
    assert mcx.is_open(guru_nanak, {"morning"}) is False
    assert mcx.is_open(guru_nanak, {"morning", "evening"}) is True
    assert nse.is_open(guru_nanak) is False
    assert mcx.is_open(date(2026, 12, 25), {"evening"}) is False  # Christmas: both sessions shut
    assert days_from(date(2026, 11, 23), 1, lambda d: mcx.is_open(d, {"evening"})) == [guru_nanak]
    assert days_from(date(2026, 11, 23), 1, lambda d: mcx.is_open(d, {"morning"})) == [
        date(2026, 11, 25)
    ]


def test_a_crude_trader_is_counted_on_mcx_days():
    assert hasattr(closures, "main_exchange"), "closures has no main_exchange(): NSE for everyone"
    crude = [
        ("MCX", at("2026-08-24", "19:05")),
        ("MCX", at("2026-08-24", "21:40")),
        ("MCX", at("2026-08-25", "20:10")),
        ("NSE", at("2026-08-25", "10:00")),
    ]
    assert closures.main_exchange(crude) == ("MCX", frozenset({"evening"}))
    index = [
        ("NSE", at("2026-08-24", "09:30")),
        ("NSE", at("2026-08-24", "11:00")),
        ("MCX", at("2026-08-24", "19:00")),
    ]
    assert closures.main_exchange(index) == ("NSE", frozenset({"day"}))
    assert closures.main_exchange([]) == ("NSE", frozenset({"day"}))  # nothing to read: NSE


# ---------- through the app ----------


def signed_in(engine):
    client = sign_up(TestClient(create_app()), engine, "C-2", "calendar")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    return client


def token(client, path="/challenge"):
    found = CSRF.search(client.get(path).text)
    assert found, f"no form on {path}"
    return found.group(1)


def start_on(client, engine, monkeypatch, today: date, length="10"):
    rc = importlib.import_module("services.production.api.routes_challenge")
    monkeypatch.setattr(rc, "trader_today", lambda: today)
    client.post(
        "/rules/set",
        data={
            "factor": "most_trades",
            "value": "2",
            "csrf_token": token(client, "/rules/set?factor=most_trades"),
        },
    )
    with make_session(engine) as sess:
        ids = list(sess.scalars(select(m.RuleDeclaration.id)))
    got = client.post(
        "/challenge/start",
        data={"length": length, "rule": [str(i) for i in ids], "csrf_token": token(client)},
        follow_redirects=False,
    )
    assert got.status_code == 303, got.text


def main_of(page: str) -> str:
    return re.search(r"<main.*?</main>", page, re.DOTALL).group(0)


def test_the_demo_trader_is_counted_on_mcx_days_and_christmas_is_skipped(engine, monkeypatch):
    client = signed_in(engine)  # the demo file: most of its trades are MCX crude, in the evening
    start_on(client, engine, monkeypatch, date(2026, 12, 22))
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge.start_day)).one() == "2026-12-23"
    page = main_of(client.get("/challenge").text)
    for d in ("2026-12-23", "2026-12-24", "2026-12-28", "2026-12-31"):
        assert formatting.day(d) in page, d
    assert formatting.day("2026-12-25") not in page


@pytest.mark.parametrize(
    ("today", "first"),
    [
        (date(2027, 1, 25), "2027-01-27"),  # the day before the holiday: it is not counted
        (date(2027, 1, 26), "2027-01-27"),  # on the holiday
        (date(2027, 1, 27), "2027-01-28"),  # on a normal Wednesday: from the next day
    ],
)
def test_an_nse_trader_is_never_counted_on_a_2027_holiday(engine, monkeypatch, today, first):
    """TICKET-1372, gate 2: Tue 26 Jan 2027 is Republic Day; Wed 27 and Thu 28 Jan NSE is open."""
    monkeypatch.setattr(closures, "main_exchange", lambda _trades: ("NSE", frozenset({"day"})))
    client = signed_in(engine)
    start_on(client, engine, monkeypatch, today)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge.start_day)).one() == first
    page = html.unescape(main_of(client.get("/challenge").text))
    assert formatting.day(first) in page
    assert formatting.day("2027-01-26") not in page
    assert "Calendar not updated yet" not in page


def test_past_the_last_announced_day_the_page_says_the_calendar_is_not_updated(engine, monkeypatch):
    """The challenge lives on /rules and its own page; the new Home (TICKET-1364) has no card."""
    client = signed_in(engine)
    start_on(client, engine, monkeypatch, date(2026, 12, 22))
    line = NOT_UPDATED.format(formatting.day("2026-12-31"))
    assert line in html.unescape(main_of(client.get("/challenge").text))


# A challenge running across the end of the demo file: ten MCX days from Mon 24 Aug 2026, the
# file's last day Mon 31 Aug. 24-28 and 31 Aug are in the file; 1-4 Sep are not yet.
AUG = [date(2026, 8, d) for d in (24, 25, 26, 27, 28, 31)]


def running_challenge(engine) -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        rule = m.RuleDeclaration(
            trader_id=trader.id,
            text="At most 1 trade in a day",
            declared_at=datetime(2026, 8, 1, tzinfo=UTC),
            factor="most_trades",
            value=1,
            applies_from="2026-08-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(rule)
        sess.flush()
        sess.add(
            m.Challenge(
                trader_id=trader.id,
                rule_ids=json.dumps([rule.id]),
                length=10,
                start_day="2026-08-24",
                started_at=datetime(2026, 8, 23, tzinfo=UTC),
                main_exchange="MCX",
                main_sessions="evening,morning",
            )
        )  # the demo file's: MCX, both sessions
        sess.commit()
        return rule.id


def expected(engine, rule_id: int) -> dict[str, set[str]]:
    """Each count's trades, worked from the file and 922's check, not from the page."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips, _imp = loader.load_for(sess, trader)
        r = sess.get(m.RuleDeclaration, rule_id)
        rule = A.Rule(r.id, r.factor, r.value, r.declared_at, r.applies_from, r.applies_to, r.text)
    wanted = {d.isoformat() for d in AUG}
    mine = [t for t in trips if t.trading_day in wanted]
    (c,) = A.count([rule], mine)
    broke = {ch.trip_id for ch in c.trades if not ch.kept}
    broken_days = {t.trading_day for t in mine if t.trip_id in broke}
    return {
        "all": {t.trip_id for t in mine},
        "kept": {t.trip_id for t in mine if t.trading_day not in broken_days},
        "broken": broke,
    }


def trades_on(client, href: str) -> int:
    page = client.get(href)
    assert page.status_code == 200, href
    return main_of(page.text).count('<article class="trade')


def hrefs(page: str) -> set[str]:
    return {html.unescape(h) for h in re.findall(r'href="(/challenge/trades[^"]*)"', page)}


def test_every_count_opens_exactly_its_trades(engine):
    client = signed_in(engine)
    rule_id = running_challenge(engine)
    want = expected(engine, rule_id)
    assert want["broken"] and want["kept"], "the fixture needs a kept and a broken day"
    links = hrefs(main_of(client.get("/challenge").text))
    assert links == {
        "/challenge/trades",
        f"/challenge/trades?rule={rule_id}&days=kept",
        f"/challenge/trades?rule={rule_id}&days=broken",
        "/challenge/trades?days=broken",
    }, links
    assert trades_on(client, "/challenge/trades") == len(want["all"])
    assert trades_on(client, f"/challenge/trades?rule={rule_id}&days=kept") == len(want["kept"])
    assert trades_on(client, f"/challenge/trades?rule={rule_id}&days=broken") == len(want["broken"])
    assert trades_on(client, "/challenge/trades?days=broken") == len(want["broken"])
    whole = client.get("/challenge/trades").text
    assert "<title>Your challenge: the trades" in whole
    listing = main_of(whole)
    for d in AUG:
        assert formatting.day(d.isoformat()) in listing, d
    assert formatting.day("2026-08-21") not in listing  # the Friday before it: not a challenge day
    # The count on Your rules opens the same trades (TICKET-1364: the challenge card left Home).
    assert "/challenge/trades" in hrefs(main_of(client.get("/rules").text))
    assert client.get("/challenge/trades?rule=0&days=kept").status_code == 404
    assert client.get("/challenge/trades?days=sideways").status_code == 404


def test_clearing_the_demo_removes_the_challenge_and_its_link(engine, monkeypatch, tmp_path):
    from services.production.accounts import deletion
    from services.production.accounts.file_store import FileStore, generate_key

    client = signed_in(engine)
    start_on(client, engine, monkeypatch, date(2026, 12, 1))
    client.post("/challenge/stop", data={"csrf_token": token(client)})
    client.post("/challenge/share", data={"csrf_token": token(client)})
    with make_session(engine) as sess:
        link = sess.scalars(select(m.Challenge.share_token)).one()
        assert link
        trader = sess.scalars(select(m.Trader)).one()
        deletion.remove_demo(sess, FileStore(tmp_path / "files", generate_key()), trader=trader)
        sess.commit()
        assert sess.scalars(select(m.Challenge)).all() == []
        assert sess.scalars(select(m.Trader)).one().id == trader.id  # his account stays
    assert TestClient(create_app()).get(f"/c/{link}").status_code == 404


def ended_challenge(client, engine, how: str) -> int:
    """The Aug challenge, ended: finished (six days long, every one in the file) or stopped."""
    rule_id = running_challenge(engine)
    if how == "finished":
        with make_session(engine) as sess:
            sess.scalars(select(m.Challenge)).one().length = len(AUG)
            sess.commit()
        client.get("/challenge")  # the files cover every day, so reading it ends it
    else:
        client.post("/challenge/stop", data={"csrf_token": token(client)})
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Challenge.ended_how)).one() == how
    return rule_id


def ended_counts(client, engine, how: str) -> None:
    rule_id = ended_challenge(client, engine, how)
    want = expected(engine, rule_id)
    page = main_of(client.get("/challenge").text)
    links = hrefs(page)
    assert links == {
        "/challenge/trades",
        "/challenge/trades?days=kept",
        f"/challenge/trades?rule={rule_id}&days=kept",
        f"/challenge/trades?rule={rule_id}&days=broken",
    }, links
    assert trades_on(client, "/challenge/trades") == len(want["all"])
    assert trades_on(client, "/challenge/trades?days=kept") == len(want["kept"])
    assert trades_on(client, f"/challenge/trades?rule={rule_id}&days=kept") == len(want["kept"])
    assert trades_on(client, f"/challenge/trades?rule={rule_id}&days=broken") == len(want["broken"])
    # The page's counts are the ones the links open: its days, and the days that broke no rule.
    with make_session(engine) as sess:
        kept_days = len(AUG) - len(
            {
                d
                for d in AUG
                if d.isoformat()
                in {
                    t.trading_day
                    for t in loader.load_for(sess, sess.scalars(select(m.Trader)).one())[0]
                    if t.trip_id in want["broken"]
                }
            }
        )
    text = re.sub(r"<[^>]+>", "", html.unescape(page))
    assert f"kept on {kept_days} of {len(AUG)} days" in text, text
    # The shared card stays the stored line, with no trades behind it.
    client.post("/challenge/share", data={"csrf_token": token(client)})
    with make_session(engine) as sess:
        row = sess.scalars(select(m.Challenge)).one()
        link, line = row.share_token, row.card_line
    shared = TestClient(create_app()).get(f"/c/{link}")
    assert shared.status_code == 200
    card = main_of(shared.text)
    assert line in html.unescape(card)
    assert "/challenge/trades" not in card and "/mirror/" not in card


def test_a_finished_challenge_s_counts_open_exactly_their_trades(engine):
    ended_counts(signed_in(engine), engine, "finished")


def test_a_stopped_challenge_s_counts_open_exactly_their_trades(engine):
    ended_counts(signed_in(engine), engine, "stopped")
