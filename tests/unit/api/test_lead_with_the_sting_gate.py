"""TICKET-1030, the gate lines read as written (review of aca0ac95): 2(a) the per-book clock line,
4 both runs drawn with a choice, 5 the busiest headline in the singular, 6 the hub's meta-language
on "What we have not told you", 7 the worst-days line's own figures.

Every record here is made up, and every expected figure is worked by hand beside its test.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from services.production.api import routes_upload
from services.production.api.app import create_app
from services.production.db.session import make_engine, run_migrations
from services.production.mirror import metrics as mx
from services.shared.conditions import multiplicity
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for
from tests.helpers.hub_answers import hub_of
from tests.helpers.scope_chapters import chapter_page, readable
from tests.helpers.scope_facts import fact_page
from tests.helpers.upload import DUPES, sign_up, upload

D = Decimal


def at(day: int, hhmm: str, net: int, tid: str) -> mx.Trip:
    """A ten-minute trade on the given September day, opened at hh:mm India time."""
    entry = datetime.fromisoformat(f"2026-09-{day:02d}T{hhmm}:00+05:30")
    return mx.Trip(
        tid,
        "WIDGETOIL",
        entry.date().isoformat(),
        entry,
        entry + timedelta(minutes=10),
        600,
        D(net),
        1,
        s.RiskUnitSourceV1.DECLARED_BUDGET,
    )


def tradebook(days: dict[str, tuple[int, ...]]) -> bytes:
    """One MCX call, 100 a lot, each bought at ₹50.00 and sold ten minutes later at 50 + net / 100,
    so each round trip's result is its net. Trades on a day open 20 minutes apart from 09:15."""
    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    rows = []
    for day, nets in days.items():
        for i, net in enumerate(nets):
            opened = 9 * 60 + 15 + 20 * i
            sell = D("50.00") + D(net) / 100
            for minutes, side, price in ((opened, "BUY", D("50.00")), (opened + 10, "SELL", sell)):
                rows.append(
                    f"{day},{minutes // 60:02d}:{minutes % 60:02d}:00,WIDGETOIL 19 NOV 5000 CALL,"
                    f"{side},INTRADAY,MCX,Commodity,100,{price:.2f},{price * 100:.2f},Traded"
                )
    return ("\n".join([header, *rows]) + "\n").encode()


def served(monkeypatch, login: str, days: dict[str, tuple[int, ...]]) -> TestClient:
    """A trader who uploaded `days`, kept gross as the sample is (no charges), so each result is its net."""
    monkeypatch.setattr(routes_upload, "_charges_for", lambda *_args: None)
    engine = make_engine(os.environ["SCOPE_DB"])
    run_migrations(engine)
    c = sign_up(TestClient(create_app()), engine, "S-1", login)
    assert upload(c, content=tradebook(days)).status_code == 303
    return c


# ---------- 2(a). Each book's clock line says "costliest hour" for a loss ----------
# One book, WIDGETOIL options. Hours opened: 10:00 +100 (+60, +40), 18:00 −300, 20:00 −200.
# Its largest hour is 18:00, −300 over 1 trade, −300 per trade: a loss, so its costliest hour.
CLOCK = [
    at(1, "10:05", 60, "a"),
    at(2, "10:10", 40, "b"),
    at(3, "18:05", -300, "c"),
    at(4, "20:05", -200, "d"),
]


def test_a_books_clock_line_says_costliest_hour_for_a_loss():
    page = readable(fact_page("clock", CLOCK))
    assert "Its costliest hour: −₹300 at 18:00, over 1 trade, −₹300 per trade." in page
    assert "Its largest result in one hour: −" not in page


# 10:00 +100 over 2 trades (+60, +40) and 18:00 −30: the largest hour is a gain, +50 a trade.
def test_a_books_clock_line_keeps_largest_result_for_a_gain():
    page = readable(
        fact_page(
            "clock", [at(1, "10:05", 60, "a"), at(2, "10:10", 40, "b"), at(3, "18:05", -30, "c")]
        )
    )
    assert "Its largest result in one hour: +₹100 at 10:00, over 2 trades, +₹50 per trade." in page
    assert "Its costliest hour" not in page


# ---------- 4. The costliest run beside the longest, both drawn, with a choice ----------
# One day, 2 Nov 2026, eight trades: −10, −10, −10, −10, +50, −500, −500, +50.
# Longest run: the first four losses, 4 × −10 = −₹40. Costliest run: the two of −500 = −₹1,000.
RUNS = {"2026-11-02": (-10, -10, -10, -10, 50, -500, -500, 50)}


@pytest.fixture()
def runs(monkeypatch):
    return served(monkeypatch, "runreader", RUNS)


def _figures(page: str) -> list[str]:
    return re.findall(r'<figure class="figure">.*?</figure>', page, re.DOTALL)


def _drawn(page: str, anchor: str) -> str:
    """The section of the page that draws one run, by its anchor."""
    part = re.search(rf'<section[^>]*id="{anchor}"[^>]*>(.*?)</section>', page, re.DOTALL)
    assert part, f"no section #{anchor}"
    return part[1]


def test_both_runs_are_drawn_with_their_figures(runs):
    page = runs.get("/mirror/fact/run").text
    assert '<details class="run__costliest"' not in page  # not behind a closed toggle
    longest, costliest = _drawn(page, "run-longest"), _drawn(page, "run-costliest")
    for part in (longest, costliest):
        assert len(_figures(part)) == 1 and "<svg" in _figures(part)[0]
    assert "−₹40" in readable(longest) and "4 losses" in readable(longest)
    assert "−₹1,000" in readable(costliest) and "2 losses" in readable(costliest)


def test_the_choice_between_the_runs_is_two_links_that_open(runs):
    page = runs.get("/mirror/fact/run").text
    choice = re.search(r'<nav class="run__choice"[^>]*>(.*?)</nav>', page, re.DOTALL)
    assert choice, "no choice between the runs"
    hrefs = re.findall(r'href="([^"]+)"', choice[1])
    assert hrefs == ["?run=longest#run-longest", "?run=costliest#run-costliest"]
    for href, first in zip(hrefs, ("run-longest", "run-costliest"), strict=True):
        got = runs.get("/mirror/fact/run" + href.split("#")[0])
        assert got.status_code == 200
        # The run he chose is drawn first; the other is still drawn below it.
        other = "run-costliest" if first == "run-longest" else "run-longest"
        assert got.text.index(f'id="{first}"') < got.text.index(f'id="{other}"')
        assert f'href="{href}" aria-current="true"' in got.text


def test_an_unknown_choice_draws_the_longest_first(runs):
    got = runs.get("/mirror/fact/run?run=anything")
    assert got.status_code == 200
    assert got.text.index('id="run-longest"') < got.text.index('id="run-costliest"')


# ---------- 5. The busiest headline, in the singular ----------
# Three days of one trade each: the busiest day is 1 trade, the usual (median) day is 1.


def test_the_busiest_headline_reads_one_trade_on_the_rendered_card():
    one_a_day = [at(d, "10:05", 10, f"o{d}") for d in (1, 2, 3)]
    card = readable(chapter_page(3, one_a_day))
    assert "1 trade, against your usual 1" in card
    assert (
        "1 trades, against" not in card
    )  # the headline; the card's second line is not this gate's


# ---------- 6 and 7, through the app ----------


@pytest.fixture()
def demo():
    engine = make_engine(os.environ["SCOPE_DB"])
    run_migrations(engine)
    c = sign_up(TestClient(create_app()), engine, "S-1", "nottoldreader")
    c.post("/upload/demo", data={"csrf_token": token_for(c)}, follow_redirects=False)
    return c


def test_the_hubs_meta_language_is_on_what_we_have_not_told_you(demo):
    told = readable(demo.get("/mirror/fact/not-told").text)
    checks_run, checks_listed = len(mx.CHECKS_RUN), len(multiplicity.family())
    assert (
        f"Every finding here clears a bar corrected for every check we run on your trades: today "
        f"{checks_run} of the {checks_listed} on our fixed list."
    ) in told
    assert (
        "Plain counts, not a finding: each book's first half of its days beside its second." in told
    )
    assert "Plain counts, not a finding: each book" not in readable(
        demo.get("/mirror/chapter/1").text
    )
    assert "Every finding here clears a bar" not in readable(demo.get("/mirror").text)


# Seven days, one trade a day: +400, +300, −100, −200, −300, −400, −500.
# Five worst days: −100 − 200 − 300 − 400 − 500 = −₹1,500. Other 2 days: +400 + 300 = +₹700.
# −1,500 is below +700, so the line holds and leads chapter 1.
WEEK = {
    "2026-11-02": (400,),
    "2026-11-03": (300,),
    "2026-11-04": (-100,),
    "2026-11-05": (-200,),
    "2026-11-06": (-300,),
    "2026-11-09": (-400,),
    "2026-11-10": (-500,),
}


def test_the_worst_days_line_pins_its_own_figures(monkeypatch):
    # Moved by hand (one story, 26 Dec 2026): the chapters' answers left Scope home; read on the
    # same record (tests/helpers/hub_answers.hub_of).
    assert served(monkeypatch, "weekreader", WEEK).get("/mirror").status_code == 200
    hub = readable(hub_of("weekreader"))
    assert "Your five worst days: −₹1,500. Your other 2 days: +₹700." in hub
