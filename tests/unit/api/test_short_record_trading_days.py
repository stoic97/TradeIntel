"""TICKET-1090 gate 3: under five counted days every page says "trading days", never "worst days".

D9 ruling on the ticket, 25 Nov (copy seat). With fewer than five days they are all the days he
has, and "worst" would say there are better ones. Made-up records, one trade a day, read as
rendered. LOSING draws the share-of-losses sentence; WINNING has no losing day and draws the
other sentence. Five days and seven read as before.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api import days_worth_a_look as worth
from services.production.api import routes_upload as up
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers.form_token import token_for
from tests.helpers.scope_chapters import chapter_page, readable, trips_from
from tests.helpers.scope_facts import fact_page
from tests.helpers.upload import sign_up

LOSING = {1: [-600], 2: [-600, -200], 4: [-400, -300, -200, -100]}
WINNING = {1: [600], 2: [600, 200], 4: [400, 300, 200, 100]}
SHORT = [
    pytest.param(nets, id=f"{kind}-{n}")
    for kind, records in (("losing", LOSING), ("winning", WINNING))
    for n, nets in records.items()
]
FIVE = [-500, -400, -300, -200, -100]
SEVEN = FIVE + [900, 700]

# The sorted list's heading and the chart's axis ends are not sentences about the counted
# days. No ruling names them; the PR lists them for D9.
NOT_RULED = (
    "Your days, worst to best",
    "worst to best",
    "worst day first",
    "worst dayyour days added up",
)


def said(html: str) -> str:
    text = readable(re.sub(r"<(script|style|svg|head)\b.*?</\1>", " ", html, flags=re.DOTALL))
    for words in NOT_RULED:
        text = text.replace(words, " ")
    return text


def pages(nets):
    trips = trips_from(nets)
    return {
        "fact": said(fact_page("worst-days", trips)),
        "card": said(chapter_page(1, trips)),
        "ending": said(fact_page("not-told", trips)),
    }


@pytest.mark.parametrize("nets", SHORT)
def test_no_short_record_page_calls_its_days_worst(nets):
    for name, text in pages(nets).items():
        assert not re.findall(r"(?i).{0,40}worst (?:trading )?days?.{0,20}", text), name


@pytest.mark.parametrize("n,total", [(2, "−₹800"), (4, "−₹1,000")])
def test_the_worst_days_page_says_trading_days(n, total):
    text = pages(LOSING[n])["fact"]
    assert f"Your {n} trading days: {total}." in text
    assert f"The dark stretch is your {n} trading days; where the line ends" in text
    # The heading and the evidence caption never said "worst": unchanged.
    assert f"The {n} days, and every trade on them." in text


@pytest.mark.parametrize("n,total", [(2, "+₹800"), (4, "+₹1,000")])
def test_with_no_losing_day_the_page_and_card_say_those_days(n, total):
    found = pages(WINNING[n])
    assert f"Those {n} days came to {total}." in found["fact"]
    assert f"Those {n} days came to {total}." in found["card"]


@pytest.mark.parametrize("nets", [LOSING[1], WINNING[1]], ids=["losing", "winning"])
def test_one_day_is_your_only_trading_day(nets):
    found = pages(nets)
    assert "The dark stretch is your only trading day; where the line ends" in found["fact"]
    assert "Only trading dayOther days" in found["card"]
    assert "Your only trading day — " in found["ending"]


def test_the_one_day_journal_step_names_the_only_trading_day():
    # On a losing one-day record the run's step takes the day, so only this one draws it.
    assert "your only trading day: 1 trade" in pages(WINNING[1])["ending"]


def no_options(nets):
    """With option trades the last page's first line is about them instead."""
    return [replace(t, is_option=False) for t in trips_from(nets)]


@pytest.mark.parametrize(
    "nets,words",
    [
        (LOSING[1], "Your only trading day came to −₹600."),
        (LOSING[2], "Your 2 trading days came to −₹800."),
        (FIVE, "Your five worst days came to −₹1,500."),
    ],
    ids=["one", "two", "five"],
)
def test_the_last_pages_first_line(nets, words):
    assert words in readable(fact_page("not-told", no_options(nets)))


def test_one_losing_day_leads_with_your_only_trading_day():
    assert "Your only trading day: −₹600." in pages(LOSING[1])["fact"]


@pytest.mark.parametrize("n,total", [(2, "−₹800"), (4, "−₹1,000")])
def test_the_card_legend_and_the_last_page_say_trading_days(n, total):
    found = pages(LOSING[n])
    assert "Trading daysOther days" in found["card"]
    assert f"Your {n} trading days — {total}." in found["ending"]
    assert f"one of your {n} trading days: 1 trade" in found["ending"]


def flags(nets):
    return {
        f.label
        for day in worth.flags_by_day(trips_from(nets)).values()
        for f in day
        if "fact/worst-days" in f.href
    }


@pytest.mark.parametrize(
    "nets,words",
    [
        (LOSING[1], "This was your only trading day, and a losing one"),
        (LOSING[2], "This was one of your 2 trading days, and a losing one"),
        (LOSING[4], "This was one of your 4 trading days, and a losing one"),
    ],
    ids=["one", "two", "four"],
)
def test_the_home_and_journal_flag(nets, words):
    assert flags(nets) == {words}


@pytest.mark.parametrize(
    "nets,words",
    [
        (LOSING[1], "Your only trading day"),
        (LOSING[2], "Your 2 trading days"),
        (LOSING[4], "Your 4 trading days"),
    ],
    ids=["one", "two", "four"],
)
def test_the_reread_row(nets, words):
    assert up._headline_figures(trips_from(nets))[up.WORST_DAYS_ROW][0] == words


@pytest.mark.parametrize("nets", [FIVE, SEVEN], ids=["exactly five", "more than five"])
def test_five_or_more_reads_as_before(nets):
    trips = trips_from(nets)
    assert flags(nets) == {"This was one of your five worst days"}
    assert up._headline_figures(trips)[up.WORST_DAYS_ROW][0] == "Your five worst days"
    fact = readable(fact_page("worst-days", trips))
    assert "Your five worst days: −₹1,500." in fact
    assert "The five days, and every trade on them." in fact
    assert "The dark stretch is your five worst days;" in fact
    assert "Five worst daysOther days" in readable(chapter_page(1, trips))
    ending = readable(fact_page("not-told", trips))
    assert "Your five worst days — −₹1,500." in ending
    assert "one of your five worst days: " in ending


# The page's name, ruled 30 Nov (TICKET-1090 comment 17617): the same rule as the body.
TITLES = {
    "one": ([-600], "Your only trading day"),
    "three": ([-600, -200, -100], "Your trading days"),
    "exactly five": (FIVE, "Your worst trading days"),
    "more than five": (SEVEN, "Your worst trading days"),
}
NAMED = re.compile(r"Your (?:worst |only )?trading days?(?!\w)")


@pytest.mark.parametrize("nets,title", TITLES.values(), ids=TITLES)
def test_every_rendered_page_names_the_worst_days_page_by_his_count(
    engine, monkeypatch, nets, title
):
    client = sign_up(TestClient(create_app()), engine, "D-9", "daysreader")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    real = loader.load_for
    monkeypatch.setattr(
        loader, "load_for", lambda sess, trader, imp=None: (trips_from(nets), real(sess, trader)[1])
    )
    with make_session(engine) as sess:  # the first page read, so Continue names the next one
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "daysreader")).one()
        sess.add(
            m.DwellEvent(
                trader_id=trader.id,
                surface="mirror_line",
                key="hidden",
                event="view",
                at=datetime.now(UTC),
                duration_ms=1500,
            )
        )
        sess.commit()
    journal = re.search(r'href="(/journals/\d+)', client.get("/journals").text).group(1)
    urls = {
        "the page": "/mirror/fact/worst-days",
        "its trades": "/mirror/fact/worst-days/trades",
        "the page before": "/mirror/fact/hidden",
        "the page after": "/mirror/fact/money",
        "chapter 1": "/mirror/chapter/1",
        "Scope home": "/mirror",
        "home": "/",
        "a Journal opened from it": f"{journal}?from=worst-days",
    }
    html = {name: client.get(url).text for name, url in urls.items()}

    # TICKET-1362: Home's Continue left with the Start here card, so "/" may name the page or
    # not at all; wherever it names it, by the same count.
    named = {name: set(NAMED.findall(page)) for name, page in html.items()}
    assert named.pop("home") <= {title}
    # Changed by hand: the chapters' answers left Scope home (rikk's sixth review, 26 Dec 2026),
    # and its first page tells one story, so it may name the page or not; never by another count.
    assert named.pop("Scope home") <= {title}
    assert named == {name: {title} for name in urls if name not in ("home", "Scope home")}
    tab = re.search(r"<title>(.*?)</title>", html["the page"], re.DOTALL).group(1)
    heading = re.search(r"<h1\b[^>]*>(.*?)</h1>", html["the page"], re.DOTALL).group(1)
    assert title in tab
    assert readable(heading) == title
