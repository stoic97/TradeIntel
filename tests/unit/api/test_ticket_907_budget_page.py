"""TICKET-907 on /budget: his own history against a number he is considering [FB-0168..0171].

The page shows what his trades did against a number; it never recommends one. New words are
pending D9. Same synthetic tradebook as test_trades_past_number_upload, worked by hand. Six
positions, all same-day. Figures are NET of charges (TICKET-1111: net = gross - fees):

    14 Oct  spread +1300 (legs -600, +1900), +200     day +1500
    15 Oct  naked sale -500, +100                     day  -400   worst day
    16 Oct  +50, +50                                  day  +100
    (the gross figures above are the designed values; the pages now show the net ones below)

Charges per trip, MCX option, 100 lots of qty each, buy value Vb, sell value Vs (price x 100):
buy side 0.00052442*Vb (0.000418+0.000001+0.00003, plus 18% on the first two), sell side
0.00099442*Vs (0.0005 CTT + 0.000419, plus 18% on the 0.000419), plus 40 brokerage + 7.20 GST.
Worked example, the -600 leg (Vb 1000, Vs 400): 0.52442 + 0.397768 + 47.2 = 48.122188,
net -648.122188. Table (gross -> fees -> net):

    5100  -600  -> 48.122188 -> -648.122188   (Vb 1000, Vs 400)
    5000 +1900  -> 50.760122 -> +1849.239878  (Vb 1100, Vs 3000)
    5300  +200  -> 48.158304 -> +151.841696   (Vb 500,  Vs 700)
    5200  -500  -> 50.49989  -> -550.49989    (Vb 2500, Vs 2000)
    5400  +100  -> 47.755094 -> +52.244906    (Vb 300,  Vs 400)
    5500   +50  -> 47.553489 -> +2.446511     (Vb 200,  Vs 250)
    5600   +50  -> 47.553489 -> +2.446511

Net: spread +1201.11769; naked sale -550.49989 (was -500); worst day 15 Oct
-550.49989 + 52.244906 = -498.254984 (was -400).
Against 400: one trade past it, 150.49989 beyond (was 100). Against 500 the naked sale now
lost 550 and is past it (was none); against 600 none is past it ("more than" is strict).
Running total, trade by trade in exit order: 151.84, 1352.96 (14 Oct); 802.46 after the
-550.50 at 11:00, then 854.71 (15 Oct); 857.16, 859.60 (16 Oct).
Deepest fall 550.49989 (was 500), 14 Oct to 15 Oct (day by day it read 498.25).
On capital 1,00,000, 550 is 0.55%: shown as 1%, never 0% for a part that is really there.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from services.production.api import formatting
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from tests.helpers.spread_upload import tradebook
from tests.helpers.upload import CSRF, upload


def _record(client, **extra):
    token = CSRF.search(client.get("/budget").text).group(1)
    client.post(
        "/budget",
        data={
            "value": "400",
            "unit": "INR",
            "effective_from": "2026-10-14",
            "csrf_token": token,
            **extra,
        },
    )


@pytest.fixture()
def loaded(client):
    assert upload(client, content=tradebook()).status_code == 303
    _record(client)
    return client


@pytest.fixture()
def with_capital(client):
    assert upload(client, content=tradebook()).status_code == 303
    _record(client, capital_amount="100000")
    return client


def text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def trips_of(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        return loader.load_for(sess, trader)[0]


# ---------- FB-0168: the number against his own losses ----------


def test_a_number_he_tries_is_counted_against_his_trades(loaded):
    page = text(loaded.get("/budget?against=400").text)
    assert "1 of your 6 same-day trades lost more than ₹400." in page
    # 150.49989 past 400 (net naked sale -550.49989, see header), worked exact and rounded
    # once: under half, 150
    assert "The part past ₹400 came to ₹150." in page


def test_a_number_none_went_past_says_none(loaded):
    # was against=500: the naked sale lost 500 gross but 550.49989 net, so it is now past 500
    page = text(loaded.get("/budget?against=600").text)
    assert "None of your 6 same-day trades lost more than ₹600." in page
    assert "The part past" not in page


def test_the_slider_asks_for_the_same_words_without_a_page_load(loaded):
    fragment = loaded.get("/budget/against?against=400", headers={"HX-Request": "true"})
    assert fragment.status_code == 200
    assert "<html" not in fragment.text.lower()
    assert "1 of your 6 same-day trades lost more than ₹400." in text(fragment.text)


@pytest.mark.parametrize("bad", ["abc", "0", "-5", ""])
def test_a_number_that_is_not_one_reads_nothing(loaded, bad):
    page = loaded.get(f"/budget?against={bad}")
    assert page.status_code == 200
    assert "same-day trades lost more than" not in text(page.text)


def test_the_slider_is_drawn_over_his_own_losses(loaded, engine):
    html = loaded.get("/budget").text
    assert 'type="range"' in html and 'name="against"' in html
    assert 'hx-get="/budget/against"' in html
    assert 'method="get" action="/budget"' in html  # works with no script
    strip = re.search(r'<svg class="against__losses".*?</svg>', html, re.DOTALL).group(0)
    losses = [t for t in mx.same_day_trips(trips_of(engine)) if t.is_loss]
    assert strip.count("<rect") == len(losses)


def test_points_per_lot_one_line_per_book(loaded, engine):
    page = text(loaded.get("/budget?against=400").text)
    rows = mx.points_per_lot(trips_of(engine), mx.Decimal(400))
    assert rows, "the tradebook's instrument has a profile"
    for row in rows:
        said = " and ".join(f"{formatting.price(pts)} points of {sym}" for sym, pts in row.parts)
        assert f"On one lot, ₹400 is {said}." in page


# ---------- FB-0170: capital as a share ----------


def test_his_worst_day_as_a_share_of_his_capital(with_capital):
    page = text(with_capital.get("/budget").text)
    # 15 Oct net: -550.49989 + 52.244906 = -498.254984 (was -400): under half, -498
    assert re.search(
        r"Your worst day, 15 Oct \d{4}, ended at −₹498\. That is 1% of your capital\.", page
    )


def test_his_deepest_fall_as_a_share_of_his_capital(with_capital):
    page = text(with_capital.get("/budget").text)
    # peak 1352.96 after 14 Oct, then the -550.49989 naked sale at 11:00 (was 500)
    assert re.search(
        r"Your deepest fall, from 14 Oct \d{4} to 15 Oct \d{4}, was ₹550\. "
        r"That is 1% of your capital\.",
        page,
    )


def test_his_biggest_premium_is_shown_when_he_bought_an_option(with_capital, engine):
    shares = mx.capital_shares(trips_of(engine), mx.Decimal("100000"))
    page = text(with_capital.get("/budget").text)
    if shares.premium:
        assert (
            f"Your biggest premium on one option was {formatting.rupees(shares.premium, signed=False)}. "
            f"That is {shares.premium_percent}% of your capital."
        ) in page
    else:
        assert "biggest premium" not in page


def test_with_no_capital_the_page_says_how_to_see_the_shares(loaded):
    page = text(loaded.get("/budget").text)
    assert "Enter your trading capital above to see these as a share of it." in page
    assert "% of your capital" not in page


# ---------- FB-0171: what recording does ----------


def test_the_page_says_plainly_what_recording_does(loaded):
    page = text(loaded.get("/budget").text)
    assert "Recording a number keeps the number and nothing else." in page
    assert "It does not and cannot stop a trade, and nothing here reaches your broker." in page
    assert "Each time you upload, the trades past it are counted again." in page


# ---------- the standing rule ----------


@pytest.mark.parametrize("path", ["/budget", "/budget?against=400", "/budget/against?against=400"])
def test_nothing_on_the_page_is_labelled_saved_avoided_kept_or_recommended(with_capital, path):
    page = text(with_capital.get(path).text).lower()
    for word in ("saved", "avoided", "kept", "recommend", "you should", "suggested"):
        assert not re.search(rf"\b{word}\b", page), word


def test_the_slider_read_opened_as_a_page_is_the_page_with_its_way_home(loaded):
    """Only the slider (htmx) gets the bare read. Typed or reloaded, it is /budget (TICKET-860)."""
    r = loaded.get("/budget/against?against=400", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/budget?against=400"


def test_with_no_day_limit_the_page_says_so_not_a_zero(loaded):
    """Pawan, 17 Nov (Q1): the day-limit declaration is its own ticket; 907 ships this state."""
    page = text(loaded.get("/budget").text)
    assert "No day limit is set, so no day is counted against one." in page


def test_the_recording_paragraph_promises_nothing_the_journal_does_not_do(loaded):
    """Pawan, 17 Nov (Q2): nothing reads the number in the Journal yet, so the copy says nothing of it."""
    html = loaded.get("/budget").text
    para = re.search(r"Recording a number keeps the number.*?</p>", html, re.DOTALL).group(0)
    assert "journal" not in para.lower()
