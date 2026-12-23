"""TICKET-1203: two small display fixes found on the trader's-eye read.

Gate (approved by rikk, as founder, 13 Dec 2026):
1. On a record with no contract expiry, /numbers doesn't offer the "Expiry day" chip and doesn't
   print the line about "shares, futures, and options whose expiry isn't in your file". It is the
   same rule 1176 applied to the expiry section (``has_expiry``). An options record is unchanged.
2. A trade limit of 1 reads "At most 1 trade in a day"; 2 or more stay plural, by the rule's own
   one-or-many nouns (the rule the chip already says "1 trade" by), not a new copy.
3. Rendered: a stocks-only /numbers without the chip, an options one with it; the rules page at
   limit 1 and limit 2.

The records are made up and worked by hand: shares carry no contract, so a stocks-only record has
no expiry to read; the demo file is NIFTY options, so its page has one.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

from sqlalchemy import event, select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers import worlds
from tests.helpers.challenge import share as share_card
from tests.helpers.challenge import start, stop
from tests.helpers.form_token import token_for

IST = ZoneInfo("Asia/Kolkata")
D = Decimal

LEFT_OUT = "shares, futures, and options whose expiry isn't in your file"


def share(tid: str, when: str, net: str) -> mx.Trip:
    """A share bought and sold the same day: no strike, no option type, no contract expiry."""
    leave = datetime.fromisoformat(when).replace(tzinfo=IST)
    entry = leave - timedelta(minutes=30)
    line = mx.TradeLine("TATASTEEL", "EQ", "Buy", 10, D(100), D(100), D(net), entry_ts=entry)
    return mx.Trip(
        trip_id=tid,
        symbol="TATASTEEL",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=1800,
        net=D(net),
        lots=None,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=False,
        lines=(line,),
    )


STOCKS = [
    share("s1", "2026-03-02T11:00", "120"),
    share("s2", "2026-03-03T11:00", "-40"),
    share("s3", "2026-03-04T11:00", "60"),
]


def plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def chips(page: str) -> list[str]:
    nav = re.search(r'<nav class="when__chips"[^>]*>(.*?)</nav>', page, re.DOTALL)
    return (
        [] if nav is None else [plain(c) for c in re.findall(r"<a [^>]*>(.*?)</a>", nav.group(1))]
    )


def _numbers(engine, monkeypatch, record, name: str, query: str = "") -> str:
    client = worlds.client_of(worlds.demo(follow=True), engine)
    if record is not None:
        real = loader.load_for
        monkeypatch.setattr(
            loader, "load_for", lambda sess, trader: (record, real(sess, trader)[1])
        )
    r = client.get("/numbers" + query)
    assert r.status_code == 200
    return r.text


# ---------- 1. Your numbers, When you trade ----------


def test_a_stocks_only_page_offers_no_expiry_day_chip(engine, monkeypatch):
    page = _numbers(engine, monkeypatch, STOCKS, "X-1")
    assert "Expiry day" not in plain(page)
    assert "?days=expiry" not in page


def test_a_stocks_only_page_prints_no_line_about_expiry_not_in_the_file(engine, monkeypatch):
    text = plain(_numbers(engine, monkeypatch, STOCKS, "X-2"))
    assert LEFT_OUT not in text
    assert "under All days only" not in text


def test_a_stocks_only_page_asked_for_expiry_day_still_shows_every_trade(engine, monkeypatch):
    # An old link with ?days=expiry draws the grid over all his trades, as All days does.
    page = _numbers(engine, monkeypatch, STOCKS, "X-3", "?days=expiry")
    assert "Expiry day" not in plain(page)
    assert page.count('class="when__cell"') == 3


def test_an_options_page_offers_the_chips_as_before(engine, monkeypatch):
    page = _numbers(engine, monkeypatch, None, "X-4")
    assert chips(page) == ["All days", "Expiry day", "Other days"]


# ---------- 2. The rules page, a trade limit of 1 ----------


def _rules_page(client, value: str) -> str:
    csrf = token_for(client)
    r = client.post(
        "/rules/today",
        data={"factor": "most_trades", "value": value, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert r.status_code == 303
    return plain(client.get("/rules/today").text).replace(" .", ".")


def test_a_limit_of_one_reads_one_trade(client):
    text = _rules_page(client, "1")
    assert "At most 1 trade in a day" in text
    assert "1 trades" not in text


def test_a_limit_of_two_stays_plural(client):
    assert "At most 2 trades in a day" in _rules_page(client, "2")


def test_the_overview_reads_one_trade_too(client):
    _rules_page(client, "1")
    # Since 1396 the tab draws today's rules when the day is asked for (Home's line asks for one)
    from services.production.api.routes_consent import trader_today

    text = plain(client.get(f"/rules?day={trader_today().isoformat()}").text)
    assert "At most 1 trade in a day" in text
    assert "1 trades" not in text


# ---------- 2b. A rule saved before the fix: its words are worked out when the page is shown ----------
# The row keeps the words it was saved with ("At most 1 trades in a day"); the page reads the rule
# from its kind and value, so it says "1 trade". The stored row is never rewritten.

OLD_ONE = "At most 1 trades in a day"


def _saved_before_the_fix(engine, value: int, text: str) -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        rule = m.RuleDeclaration(
            trader_id=trader.id,
            text=text,
            declared_at=datetime(2026, 3, 1, 9, tzinfo=IST),
            factor="most_trades",
            value=value,
            applies_from="2026-03-01",
            applies_to=None,
            screen="standing",
        )
        sess.add(rule)
        sess.commit()
        return rule.id


def _stored_text(engine, rule_id: int) -> str:
    with make_session(engine) as sess:
        return sess.get(m.RuleDeclaration, rule_id).text


def test_a_limit_of_one_saved_before_the_fix_reads_one_trade(client, engine):
    rule_id = _saved_before_the_fix(engine, 1, OLD_ONE)
    text = plain(client.get("/rules").text)
    assert "At most 1 trade in a day" in text
    assert "1 trades" not in text
    assert _stored_text(engine, rule_id) == OLD_ONE  # the row is untouched


def test_a_limit_of_two_saved_before_the_fix_stays_plural(client, engine):
    _saved_before_the_fix(engine, 2, "At most 2 trades in a day")
    assert "At most 2 trades in a day" in plain(client.get("/rules").text)


# ---------- 2c. An ended challenge's card: counts as stored, its rules' words as the rules say now ----------
# The stored line is a record of the counts it ended with; its rules part is worked out from the
# challenge's own rule rows when the card is drawn, here and on the signed-out /c/<token>. Neither
# the stored line nor the rule row is rewritten, and the public page still never reads his record.

OLD_CARD = "Stopped on day 0 of 10 · the rules you set: At most 1 trades in a day · no day of it in a file yet"
NEW_CARD = "Stopped on day 0 of 10 · the rules you set: At most 1 trade in a day · no day of it in a file yet"


def _ended_before_the_fix(client, engine) -> str:
    """A limit-1 rule and a challenge on it, stopped at once and shared, its rule row and card line
    holding the words as they were stored before the fix."""
    _saved_before_the_fix(engine, 1, OLD_ONE)
    start(client, engine)
    stop(client)
    share_card(client)
    with make_session(engine) as sess:
        row = sess.scalars(select(m.Challenge)).one()
        row.card_line = OLD_CARD  # as a challenge ended before the fix stored it
        sess.commit()
        return row.share_token


def _stored_card(engine) -> str:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Challenge.card_line)).one()


def test_an_ended_card_saved_before_the_fix_reads_one_trade_on_challenge(client, engine):
    _ended_before_the_fix(client, engine)
    text = plain(client.get("/challenge").text)
    assert NEW_CARD in text
    assert "1 trades" not in text
    assert _stored_card(engine) == OLD_CARD  # the stored line is untouched


def test_an_ended_card_saved_before_the_fix_reads_one_trade_signed_out(client, engine, monkeypatch):
    link = _ended_before_the_fix(client, engine)

    def refuse(*_a, **_k):
        raise AssertionError("the public card read the owner's record")

    monkeypatch.setattr(loader, "load_for", refuse)
    seen: list[str] = []
    visitor = worlds.signed_out()
    event.listen(
        visitor.app.state.engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, *a: seen.append(statement.lower()),
    )
    page = visitor.get(f"/c/{link}")
    assert page.status_code == 200
    text = plain(page.text)
    assert NEW_CARD in text
    assert "1 trades" not in text
    for table in ("trip", "import", "raw_file", "import_row"):  # only the challenge and its rules
        assert not any(
            f" {table} " in s or f'"{table}"' in s or f" {table}\n" in s for s in seen
        ), table
    assert _stored_card(engine) == OLD_CARD
