"""TICKET-1310: "Your strikes and expiries", a fact page in chapter 2.

Each single option is placed by its strike against the underlying's price when it was opened (in,
at or out of the money, split into calls and puts) and by the weekdays its contract had left (expiry
day, 1-2 days, 3 days or more). Each cell gives its trades, its result after charges and how many
of 100 made money, the rate only from 30 trades; each cell opens its trades.

The expected values below are worked by hand from the definition (docs/product/definitions_v1.md,
section 17), never read back from the program. The words are typed from the D9 request on the
ticket (comment 18633), signed in 18634.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from services.production.api import option_marks
from services.production.api import scope_map as S
from services.production.mirror import metrics as mx
from services.production.mirror import option_chain as oc
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")

TITLE = "Your strikes and expiries"
GRID_CAPTION = (
    "Your single options by strike against the market when you opened them, after charges"
)
LEFT_CAPTION = (
    "Your single options by the trading days their contract had left when you opened them, "
    "after charges"
)
ROW_LABELS = (
    "Calls, in the money",
    "Calls, at the money",
    "Calls, out of the money",
    "Puts, in the money",
    "Puts, at the money",
    "Puts, out of the money",
)
LEFT_LABELS = ("Expiry day", "1–2 days", "3 days or more")
HOLIDAYS = "Days to expiry count weekdays. Exchange holidays are not taken off."
SPREADS = "Spreads and other positions of several legs are not placed: they have no one strike."


# ---------- the definition, by hand ----------


@pytest.mark.parametrize(
    ("kind", "strike", "price", "step", "expected"),
    [
        # step 50, half a step 25: |strike - price| <= 25 is at the money
        ("CE", "22950", "22970", "50", "atm"),  # 20 away
        ("CE", "22945", "22970", "50", "atm"),  # exactly 25 away: at
        ("CE", "22940", "22970", "50", "itm"),  # 30 below the price: a call in the money
        ("CE", "23000", "22970", "50", "otm"),  # 30 above: a call out of the money
        ("PE", "23000", "22970", "50", "itm"),  # 30 above: a put in the money
        ("PE", "22940", "22970", "50", "otm"),  # 30 below: a put out of the money
    ],
)
def test_moneyness_by_hand(kind, strike, price, step, expected):
    assert oc.moneyness(kind, D(strike), D(price), D(step)) == expected


@pytest.mark.parametrize(
    ("opened", "expiry", "weekdays", "row"),
    [
        (date(2026, 3, 5), date(2026, 3, 5), 0, "expiry-day"),  # Thursday on its own expiry
        (date(2026, 3, 4), date(2026, 3, 5), 1, "1-2"),  # Wed to Thu
        (date(2026, 3, 3), date(2026, 3, 5), 2, "1-2"),  # Tue to Thu: Wed, Thu
        (date(2026, 3, 2), date(2026, 3, 5), 3, "3-plus"),  # Mon to Thu: Tue, Wed, Thu
        (date(2026, 3, 6), date(2026, 3, 10), 2, "1-2"),  # Fri to Tue: Mon, Tue (weekend skipped)
    ],
)
def test_weekdays_to_expiry_by_hand(opened, expiry, weekdays, row):
    assert oc.weekdays_between(opened, expiry) == weekdays
    assert oc.left_bucket(opened, expiry) == row


def test_the_step_is_the_smallest_gap_between_his_own_strikes():
    assert oc.steps({"NIFTY": {D(22900), D(23000), D(22950)}, "SENSEX": {D(80000)}}) == {
        "NIFTY": D(50)
    }  # SENSEX: one strike, no gap, no step


# ---------- the cells, by hand ----------


def _option(tid: str, kind: str, strike: int, net: int) -> mx.Trip:
    opened = datetime(2026, 3, 2, 10, 0, tzinfo=IST)
    line = mx.TradeLine(
        symbol="NIFTY",
        segment="OPT",
        side="Buy",
        quantity=1,
        entry_price=D(5),
        exit_price=D(6),
        net=D(net),
        strike=D(strike),
        option_type=kind,
        entry_ts=opened,
    )
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=opened.replace(hour=11),
        holding_seconds=3600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        lines=(line,),
    )


def _share(tid: str, net: int) -> mx.Trip:
    opened = datetime(2026, 3, 2, 10, 0, tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol="SBIN",
        trading_day="2026-03-02",
        entry_ts=opened,
        exit_ts=opened.replace(hour=11),
        holding_seconds=3600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=False,
    )


# Hand-worked fixture.
# Calls, in the money: 30 trades, nets cycling +40, -20 -> 15 wins, 15 losses:
#   net 15*40 - 15*20 = 600 - 300 = 300; made money 15 of 30 = 50
# Calls, out of the money: 2 trades, -10 and -30 -> net -40; under 30, no rate
# Puts, at the money: 1 trade, +70 (placed from the day's close) -> net 70; no rate
# One put not placed (no price that minute or day): in no cell, counted as not placed
# One share: not a single option, in no cell and not counted as an option at all
# Expiry rows: the 30 in-the-money calls opened 3 weekdays out (3 days or more, net 300, rate 50),
#   the 2 out-of-the-money calls on expiry day (net -40), the at-the-money put 1 day out (net 70),
#   the unplaced put 2 days out (1-2 days: it has an expiry even with no price): 1-2 days holds
#   the put +70 and the unplaced put's -15 -> net 55, 2 trades
FIXTURE = (
    [_option(f"ci{i}", "CE", 22900, 40 if i % 2 == 0 else -20) for i in range(30)]
    + [_option("co1", "CE", 23100, -10), _option("co2", "CE", 23100, -30)]
    + [_option("pa1", "PE", 22950, 70), _option("pn1", "PE", 22950, -15)]
    + [_share("sh1", 999)]
)
MARKS = {
    **{f"ci{i}": oc.Mark(f"ci{i}", "call", "itm", "3-plus") for i in range(30)},
    "co1": oc.Mark("co1", "call", "otm", "expiry-day"),
    "co2": oc.Mark("co2", "call", "otm", "expiry-day"),
    "pa1": oc.Mark("pa1", "put", "atm", "1-2", from_close=True),
    "pn1": oc.Mark("pn1", "put", None, "1-2"),
}


def _cells(chain: oc.Chain) -> dict[str, oc.Cell]:
    return {c.key: c for row in chain.grid for c in row}


def test_every_cell_equals_the_hand_worked_fixture():
    got = oc.chain(FIXTURE, MARKS)
    cells = _cells(got)
    assert [c.label for row in got.grid for c in row] == list(ROW_LABELS)
    assert (cells["call-itm"].trades, cells["call-itm"].net) == (30, D(300))
    assert cells["call-itm"].rate_percent == D(50)
    assert (cells["call-otm"].trades, cells["call-otm"].net, cells["call-otm"].rate_percent) == (
        2,
        D(-40),
        None,
    )
    assert (cells["put-atm"].trades, cells["put-atm"].net) == (1, D(70))
    for empty in ("call-atm", "put-itm", "put-otm"):
        assert (cells[empty].trades, cells[empty].net) == (0, D(0))
    assert (got.options, got.placed, got.timed, got.from_close) == (34, 33, 34, 1)


def test_every_expiry_row_equals_the_hand_worked_fixture():
    rows = {c.key: c for c in oc.chain(FIXTURE, MARKS).left}
    assert [c.label for c in oc.chain(FIXTURE, MARKS).left] == list(LEFT_LABELS)
    assert (rows["expiry-day"].trades, rows["expiry-day"].net) == (2, D(-40))
    assert (rows["1-2"].trades, rows["1-2"].net) == (2, D(55))
    assert (rows["3-plus"].trades, rows["3-plus"].net, rows["3-plus"].rate_percent) == (
        30,
        D(300),
        D(50),
    )


def test_a_spread_is_never_placed():
    spread = _option("sp1", "CE", 22900, 10)
    spread = mx.Trip(**{**spread.__dict__, "lines": spread.lines * 2})
    assert oc.single_option(spread) is None
    assert oc.chain([spread], {"sp1": oc.Mark("sp1", "call", "itm", "1-2")}).options == 0


# ---------- the page ----------

# A made-up Dhan tradebook: two contracts with strikes (a call at 5000 and a put at 5100) on one day,
# so the record holds single options with their strikes, which the contract fixture predates.
CHAIN_FILE = (
    b"Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status\n"
    b"2026-10-14,09:20:01,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded\n"
    b"2026-10-14,10:11:30,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,Commodity,100,52.15,5215.00,Traded\n"
    b"2026-10-14,11:05:00,WIDGETOIL 19 NOV 5100 PUT,BUY,INTRADAY,MCX,Commodity,100,40.00,4000.00,Traded\n"
    b"2026-10-14,12:15:00,WIDGETOIL 19 NOV 5100 PUT,SELL,INTRADAY,MCX,Commodity,100,39.50,3950.00,Traded\n"
)


@pytest.fixture()
def chain_client(engine):
    from tests.helpers.upload import upload, upload_client

    c = upload_client(engine)
    assert upload(c, content=CHAIN_FILE).status_code == 303
    return c


def _place_every_option(monkeypatch):
    """Every single option placed by hand: by its type, in the money, 3 days or more out. The
    page's words and links are what these tests read; the marks' own rules are tested above."""

    def fake(_sess, _imp, trips, _prices=None):
        return {
            t.trip_id: oc.Mark(
                t.trip_id,
                "call" if oc.single_option(t).option_type == "CE" else "put",
                "itm",
                "3-plus",
            )
            for t in trips
            if oc.single_option(t) is not None
        }

    monkeypatch.setattr(option_marks, "load", fake)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_strikes_is_a_chapter_two_fact_off_the_phone_dial():
    chapter, _ = S.chapter_of("strikes")
    assert chapter.number == 2
    assert S.FACTS["strikes"].title == TITLE
    assert S.FACTS["strikes"].on_phone_dial is False


def test_the_page_draws_both_tables_in_the_signed_words(chain_client, monkeypatch):
    _place_every_option(monkeypatch)
    text = _text(chain_client.get(S.fact_href("strikes", lens=False)).text)
    assert TITLE in text
    assert GRID_CAPTION in text and LEFT_CAPTION in text
    for label in ROW_LABELS + LEFT_LABELS:
        assert label in text, label
    assert HOLIDAYS in text and SPREADS in text
    assert "Strike against the market" in text and "Days to expiry" in text
    # the call and the put, each placed in the money: one trade in each of those two cells
    assert re.search(r"Calls, in the money 1 ", text) and re.search(r"Puts, in the money 1 ", text)


def test_each_filled_cell_opens_its_trades(chain_client, monkeypatch):
    _place_every_option(monkeypatch)
    html = chain_client.get(S.fact_href("strikes", lens=False)).text
    hrefs = sorted(
        {h.replace("&amp;", "&") for h in re.findall(r'href="([^"]*chain=[^"]*)"', html)}
    )
    assert hrefs == [
        S.see_all_href("strikes", chain="call-itm"),
        S.see_all_href("strikes", chain="put-itm"),
    ]
    listing = chain_client.get(hrefs[0])
    assert listing.status_code == 200
    assert (
        "5000 CE" in listing.text
        and "5100 PE" not in _text(listing.text).split("Strike against")[-1]
    )


def test_the_page_calls_no_cell_best_worst_or_a_leak(chain_client, monkeypatch):
    _place_every_option(monkeypatch)
    html = chain_client.get(S.fact_href("strikes", lens=False)).text
    section = html[
        html.find('<section class="strikes"') : html.find(
            "</section>", html.find('<section class="strikes"')
        )
    ]
    assert section, "the strikes section is missing"
    for word in ("best", "worst", "leak", "pattern", "should"):
        assert not re.search(rf"\b{word}\b", section.lower()), word


def test_a_record_with_no_single_option_says_not_enough(client):
    """The contract fixture predates strikes on its legs: nothing to place, so no tables."""
    html = client.get(S.fact_href("strikes", lens=False)).text
    assert GRID_CAPTION not in _text(html)


def test_the_dial_wedge_says_it_in_the_amended_words(chain_client):
    """D9 amendment (comments 18654 and 18656, signed in 18657): "strike" is retired from the dial,
    so the wedge says "in or out of the money"."""
    from services.production.api import scope_facts as SF
    from tests.helpers.scope_chapters import IMP

    html = chain_client.get(S.chapter_href(2)).text
    assert "scope__svg" not in html  # the chapter page draws no dial: only Scope home does
    view = SF.chapter_view(2, SF.facts(SF.record_context(FIXTURE), IMP))
    [wedge] = [i for i in view["desktop_items"] if i["name"] == S.FACTS["strikes"].title]
    said = " ".join(wedge["label"].split())
    assert "single options, in or out of the money and by days to expiry" in said
    # (test_dial_states_facts holds every wedge free of the retired words)
