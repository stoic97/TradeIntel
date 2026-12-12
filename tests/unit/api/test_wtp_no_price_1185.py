"""TICKET-1185, gate 5: no price is stated on a trader-facing surface (1158's related ruling,
Pawan, 5 Dec 2026). The pay question is a measurement; the page around it names no price.

Read on the rendered day page, with the question on it: the only rupee amount inside the
question is the one in the question's own words, and nothing outside it speaks of a price. The
page's other rupee amounts are his own results, which are figures, not prices.
And through the route, an answer keeps the sign of the day it was given on (gate 3).
"""

from __future__ import annotations

import html as htmllib
import re

import pytest
from sqlalchemy import select

from services.production.api import routes_journal
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import wtp
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from tests.helpers.journals import CSRF, _journals, journals_client, journals_engine

RUPEES = re.compile(r"₹\s*[\d,]+(?:\.\d+)?")


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _a_day(engine) -> m.Journal:
    return next(j for j in _journals(engine) if j.period_start == j.period_end)


def _readable(fragment: str) -> str:
    return htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", fragment).split()))


def _question_form(html: str) -> str:
    return html.split('id="one-question"', 1)[1].split("</form>", 1)[0]


def test_the_question_shows_no_rupee_amount_beyond_its_own_words(engine, client, monkeypatch):
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **kw: True)
    html = client.get(f"/journals/{_a_day(engine).id}").text
    assert 'id="one-question"' in html, "the control: the question is on the page"
    shown = RUPEES.findall(_readable(_question_form(html)))
    assert shown == RUPEES.findall(wtp.QUESTION), shown


def test_no_price_is_stated_anywhere_else_on_the_page(engine, client, monkeypatch):
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **kw: True)
    html = client.get(f"/journals/{_a_day(engine).id}").text
    before, after = html.split('id="one-question"', 1)
    rest = _readable(before + after.split("</form>", 1)[1])
    lowered = rest.lower()
    for words in (
        "a month",
        "per month",
        "/month",
        "subscription",
        "early-bird",
        "early bird",
        "would you pay",
        "pricing",
    ):
        assert words not in lowered, words


def test_an_answer_through_the_route_keeps_its_days_sign(engine, client, monkeypatch):
    monkeypatch.setattr(routes_journal.wtp, "ask_here", lambda *a, **kw: True)
    day = _a_day(engine)
    page = client.get(f"/journals/{day.id}").text
    response = client.post(
        f"/journals/{day.id}/wtp",
        follow_redirects=False,
        data={"answer": "maybe", "csrf_token": CSRF.search(page).group(1)},
    )
    assert response.status_code == 303
    with make_session(engine) as sess:
        trader = sess.get(m.Trader, day.trader_id)
        net = next(
            d.net
            for d in mx.daily_series(loader.load_for(sess, trader)[0])
            if d.trading_day == day.period_start
        )
        stored = sess.scalars(select(m.WtpAnswer)).one()
    sign = 1 if net > 0 else -1 if net < 0 else 0
    assert getattr(stored, "day_net_sign", None) == sign, net
