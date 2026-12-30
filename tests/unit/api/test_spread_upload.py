"""A spread on the screens: one position, its legs under it, every rupee counted [TICKET-810].

Through a real upload. Synthetic rows, worked by hand, a unit of 100 throughout:

  14 Oct  bought 5100 at 10, sold at 4: -600. Sold 5000 at 30, bought at 11: +1900. One
          position, five seconds apart, +1300. Bought 5300 at 5, sold at 7: +200.
          The day is +1500.
  15 Oct  sold 5200 at 20, bought at 25: -500, a naked sale, uncapped. Bought 5400 at 3,
          sold at 4: +100. The day is -400.
  16 Oct  bought 5500 at 2, sold at 2.50: +50. Bought 5600 at 2, sold at 2.50: +50.

Seven legs in six positions, gross total +1200 (+1500, -400, +100).

TICKET-1111: charges are on, so every figure the pages show is NET = gross - fees. Dhan
MCX options, one trip = one leg, quantity 100. Per trip: brokerage 2 orders x 20 = 40, GST on
it 7.20; buy side exchange 0.000418 + SEBI 0.000001 + stamp 0.00003 on the buy value; sell
side CTT 0.0005 + exchange 0.000418 + SEBI 0.000001 on the sell value; GST 0.18 on each
side's exchange + SEBI. Worked example, "Bought 5100 CE" (buy 100@10 = 1000, sell 100@4 = 400):
  buy side   1000 x (0.000418 + 0.000001 + 0.00003) = 0.449,  GST 0.18 x 1000 x 0.000419 = 0.07542
  sell side   400 x (0.0005 + 0.000418 + 0.000001) = 0.3676, GST 0.18 x 400 x 0.000419 = 0.030168
  fees 0.449 + 0.07542 + 0.3676 + 0.030168 + 40 + 7.2 = 48.122188; net -600 - 48.122188 = -648.122188
Per trip (gross -> fees -> net):
  14 Oct  5100 CE   -600  -> 48.122188  -> -648.122188   (was -600)
          5000 CE  +1900  -> 50.760122  -> +1849.239878  (was +1900)
          position +1300  -> 98.88231   -> +1201.11769   (was +1300)
          5300 CE   +200  -> 48.158304  -> +151.841696   (was +200)
          the day  +1500  -> 147.040614 -> +1352.959386  (was +1500)
  15 Oct  5200 CE   -500  -> 50.49989   -> -550.49989     (was -500, the naked sale)
          5400 CE   +100  -> 47.755094  -> +52.244906    (was +100)
          the day   -400  -> 98.254984  -> -498.254984   (was -400)
  16 Oct  5500 CE    +50  -> 47.553489  -> +2.446511     (was +50)
          5600 CE    +50  -> 47.553489  -> +2.446511     (was +50)
          the day   +100  -> 95.106978  -> +4.893022     (was +100)
Net total 859.597424 (was 1200) = 1201.11769 + 151.841696 - 550.49989 + 52.244906 + 2.446511
+ 2.446511. Pages round each rupee figure once, half away from zero.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.shared.schemas import scope_v1 as s
from tests.helpers.spread_upload import loaded, text, tradebook
from tests.helpers.upload import CSRF, upload


@pytest.fixture()
def uploaded(client, engine):
    response = upload(client, content=tradebook())
    assert response.status_code == 303
    return client


def spread(engine):
    return next(t for t in loaded(engine) if t.legs)


def test_nothing_is_refused(uploaded, engine):
    with make_session(engine) as sess:
        assert sess.scalars(select(m.SkippedTrip)).all() == []
        assert sess.scalars(select(m.Import)).one().trips_refused == 0
        assert len(sess.scalars(select(m.Trip)).all()) == 7


def test_the_two_legs_share_a_position_and_the_rest_have_none(uploaded, engine):
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip)).all()
    linked = [r for r in rows if r.position_id]
    assert len(linked) == 2
    assert len({r.position_id for r in linked}) == 1


def test_every_leg_keeps_its_strike_and_type(uploaded, engine):
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip)).all()
    assert {(r.option_type, int(r.strike)) for r in rows if r.position_id} == {
        ("CE", 5000),
        ("CE", 5100),
    }


def test_the_record_reads_positions(uploaded, engine):
    trips = loaded(engine)
    assert len(trips) == 6
    # 859.597424 net (was 1200 gross): the header's per-trip table
    assert sum(t.net for t in trips) == Decimal("859.597424")


def test_the_spread_is_its_legs_added_up(uploaded, engine):
    p = spread(engine)
    # -648.122188 + 1849.239878 = 1201.11769 (was 1300): the header's per-trip table
    assert p.net == Decimal("1201.11769")
    assert p.trading_day == "2026-10-14"
    assert [(leg.label, leg.net) for leg in p.legs] == [
        ("Bought 5100 CE", Decimal("-648.122188")),
        ("Sold 5000 CE", Decimal("1849.239878")),
    ]


def test_the_spreads_day_reads_as_the_trader_reads_it(uploaded):
    page = text(uploaded.get("/mirror/fact/worst-days").text)
    # 1201.11769 + 151.841696 = 1352.959386, past half: the nearer rupee, 1,353 (was +1,500)
    assert "+₹1,353" in page


def test_a_spread_is_one_trade_with_its_legs_shown(uploaded):
    """Section 3 of the feedback: a spread is shown as one position with its legs."""
    page = text(uploaded.get("/mirror/fact/money").text)
    # net 1201.11769 -> 1,201 (was 1,300); legs -648.122188 -> 648, 1849.239878 -> 1,849
    assert "+₹1,201" in page
    assert "Bought 5100 CE −₹648" in page
    assert "Sold 5000 CE +₹1,849" in page


def test_the_leg_alone_is_not_ranked(uploaded, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        trips = loader.load_for(sess, trader)[0]
    assert Decimal(1900) not in {t.net for t in trips}
    assert Decimal(-600) not in {t.net for t in trips}


def test_a_naked_sale_shows_uncapped_and_its_money_counts(uploaded, engine):
    # 5200 CE sold 20, bought 25: gross -500, fees 50.49989, net -550.49989 (header table)
    naked = next(t for t in loaded(engine) if t.net == Decimal("-550.49989"))
    assert naked.risk_unit_source is s.RiskUnitSourceV1.UNCAPPED
    assert "Uncapped" in text(uploaded.get("/mirror/fact/risk").text)


def test_a_capped_spread_is_not_labelled_uncapped(uploaded, engine):
    assert spread(engine).risk_unit_source is s.RiskUnitSourceV1.STRUCTURE_MAX_LOSS


def test_neither_is_ever_a_denominator():
    assert s.RiskUnitSourceV1.UNCAPPED not in s.SHOWABLE_DENOMINATORS
    assert s.RiskUnitSourceV1.STRUCTURE_MAX_LOSS not in s.SHOWABLE_DENOMINATORS


def test_the_risk_fact_counts_them_on_their_own_rows(uploaded):
    page = text(uploaded.get("/mirror/fact/risk").text)
    assert "A spread's maximum loss 1" in page
    assert "Uncapped: a sold option 1" in page


@pytest.mark.parametrize("path", ["/mirror/fact/risk", "/mirror/chapter/4"])
def test_chapter_four_says_it_in_plain_words(uploaded, path):
    """Annex H section 6. With no stop and no budget this fact is in its not-in-file state,
    which hides the table, so the sentence has to live outside it."""
    page = text(uploaded.get(path).text)
    assert "1 trade was a sold option with no cap on its loss, so it has no risk figure." in page
    assert "Its rupees are counted." in page


def test_a_declared_budget_still_outranks_a_structure(uploaded, engine):
    page = uploaded.get("/budget").text
    uploaded.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-10-01",
            "csrf_token": CSRF.search(page).group(1),
        },
    )
    assert spread(engine).risk_unit_source is s.RiskUnitSourceV1.DECLARED_BUDGET


def declare_a_budget(client):
    page = client.get("/budget").text
    client.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-10-01",
            "csrf_token": CSRF.search(page).group(1),
        },
    )


def test_a_budget_measures_the_naked_sale_and_it_still_reads_uncapped(uploaded, engine):
    """A budget outranks a risk figure (Annex H section 6). Uncapped is not a figure: the
    position can still lose without limit, so the label stays (the ticket's gate)."""
    declare_a_budget(uploaded)
    naked = next(t for t in loaded(engine) if t.net == Decimal("-550.49989"))  # was -500 gross
    assert naked.risk_unit_source is s.RiskUnitSourceV1.DECLARED_BUDGET
    assert naked.uncapped is True
    assert "· Uncapped" in text(uploaded.get("/mirror/fact/risk").text)


def test_a_budget_leaves_the_plain_words_in_place(uploaded):
    declare_a_budget(uploaded)
    page = text(uploaded.get("/mirror/fact/risk").text)
    assert "1 trade was a sold option with no cap on its loss" in page


def test_a_capped_spread_never_reads_uncapped_under_a_budget(uploaded, engine):
    declare_a_budget(uploaded)
    assert spread(engine).uncapped is False


def journal_for(engine, day: str) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Journal.id).where(m.Journal.period_start == day)).one()


def _say_yes(client, jid: int) -> None:
    """TICKET-906: an old day asks "Do you remember this day?" before its trades. Say yes."""
    first = client.get(f"/journals/{jid}").text
    client.post(
        f"/journals/{jid}/remember",
        data={"answer": "yes", "csrf_token": CSRF.search(first).group(1)},
    )


def test_a_journal_lists_the_spread_as_one_trade(uploaded, engine):
    jid = journal_for(engine, "2026-10-14")
    _say_yes(uploaded, jid)
    html = uploaded.get(f"/journals/{jid}?then=day").text  # the day's timeline (1390)
    page = text(html)
    # 09:30:00 to 15:00:05 is 19,805 seconds, which the lists cut to 330 minutes
    # net 1201.11769 -> 1,201 (was 1,300). The day runs to 1352.959386 -> 1,353, so 5300 CE is
    # printed as the step 1,353 - 1,201 = +152 (its own 151.841696 also rounds to 152; was 200)
    assert "09:30 WIDGETOIL · 2 legs +₹1,201 held 330 min" in page
    assert "+₹152" in page
    assert not re.search(r"Trade \d", page)
    assert html.count('<li class="jx-tl__trade"') == 2


def test_a_journal_answer_on_a_spread_is_saved(uploaded, engine):
    jid = journal_for(engine, "2026-10-14")
    _say_yes(uploaded, jid)
    page = uploaded.get(f"/journals/{jid}").text
    form = re.search(r'name="trip_id" value="([^"]+)"', page).group(1)
    assert form == spread(engine).trip_id
    response = uploaded.post(
        f"/journals/{jid}/field",
        data={"trip_id": form, "csrf_token": CSRF.search(page).group(1), "stop": "before_entry"},
        follow_redirects=False,
    )
    assert response.status_code in (200, 303)


def test_home_counts_the_spread_in_the_verdict_and_its_day_as_two_trades(uploaded, engine):
    """14 Oct made +1,353 net from the spread and one trade (was +1,500 gross); 15 Oct -498 (was
    -400); 16 Oct +4 (was +100). Home lists only days the report names, and a winning day isn't
    one, so the day's count is on its own Journal."""
    # 859.597424 net, past half: the nearer rupee, 860 (was 1,200): the header's per-trip table. Changed by hand
    # (one story, 26 Dec 2026): Scope home says the result in one line.
    assert "Your trades made ₹860" in text(uploaded.get("/mirror").text)
    day = journal_for(engine, "2026-10-14")
    _say_yes(uploaded, day)
    assert uploaded.get(f"/journals/{day}?then=day").text.count('<li class="jx-tl__trade"') == 2
