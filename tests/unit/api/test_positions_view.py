"""TICKET-1316: option legs read as the positions he built, as a view of the trade list.

Legs on the same underlying and expiry opened within five minutes of each other show together;
a leg added on that underlying and expiry while the group is still open marks it adjusted; a
close and an open in the next expiry within five minutes marks it rolled. Grouping is a view:
no trade, figure or record changes, and the list without it is exactly as before.

Made-up record, worked by hand from the gate (small numbers, no trader's data):

- Spread, NIFTY 5 Mar: bought 22000 CE 09:20, sold 22100 CE 09:22, both out 10:00.
  Nets 30 and -10: the group is two legs, one bought, one sold, net 20.
- Four legs, NIFTY 5 Mar: sold 21000 PE 11:00, bought 20900 PE 11:02, sold 23200 CE 11:03,
  bought 23300 CE 11:04, all out 14:00; then sold 20950 PE 12:30 while they were open (an
  adjustment). Nets 40, -15, 25, -10, 5: five legs, two bought, three sold, adjusted, net 45.
- Roll, BANKNIFTY: sold 48000 CE (5 Mar expiry) 09:30 to 13:00, net 50; sold 48100 CE (12 Mar
  expiry) opened 13:02, out 15:00, net 20: two legs, none bought, two sold, rolled, net 70.
- Unrelated, kept single: FINNIFTY 20000 CE 10:30 to 10:40 (another underlying, alone), net 7;
  NIFTY 22050 PE (5 Mar) opened 15:00, after every NIFTY group had closed, net -4.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from services.production.api import leg_groups as LG
from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
DAY = "2026-03-02"
WEEK1, WEEK2 = date(2026, 3, 5), date(2026, 3, 12)


def at(hhmm: str) -> datetime:
    return datetime.fromisoformat(f"{DAY}T{hhmm}:00").replace(tzinfo=IST)


EXPIRIES: dict[tuple, date | None] = {}


def opt(tid, under, strike, kind, side, opened, closed, net, expiry=WEEK1):
    line = mx.TradeLine(
        under,
        "OPT",
        side,
        1,
        None,
        None,
        D(str(net)),
        strike=D(str(strike)),
        option_type=kind,
        entry_ts=at(opened),
    )
    EXPIRIES[loader.expiry_key(line)] = expiry
    return mx.Trip(
        trip_id=tid,
        symbol=under,
        trading_day=DAY,
        entry_ts=at(opened),
        exit_ts=at(closed),
        holding_seconds=int((at(closed) - at(opened)).total_seconds()),
        net=D(str(net)),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


TRIPS = [
    opt("s1", "NIFTY", 22000, "CE", "Buy", "09:20", "10:00", 30),
    opt("s2", "NIFTY", 22100, "CE", "Sell", "09:22", "10:00", -10),
    opt("r1", "BANKNIFTY", 48000, "CE", "Sell", "09:30", "13:00", 50),
    opt("u1", "FINNIFTY", 20000, "CE", "Buy", "10:30", "10:40", 7),
    opt("f1", "NIFTY", 21000, "PE", "Sell", "11:00", "14:00", 40),
    opt("f2", "NIFTY", 20900, "PE", "Buy", "11:02", "14:00", -15),
    opt("f3", "NIFTY", 23200, "CE", "Sell", "11:03", "14:00", 25),
    opt("f4", "NIFTY", 23300, "CE", "Buy", "11:04", "14:00", -10),
    opt("a1", "NIFTY", 20950, "PE", "Sell", "12:30", "14:00", 5),
    opt("r2", "BANKNIFTY", 48100, "CE", "Sell", "13:02", "15:00", 20, expiry=WEEK2),
    opt("u2", "NIFTY", 22050, "PE", "Buy", "15:00", "15:10", -4),
]


def groups():
    return {tuple(sorted(t.trip_id for t in g.trips)): g for g in LG.group_legs(TRIPS, EXPIRIES)}


def test_the_window_is_set_in_one_place_and_is_five_minutes():
    assert LG.GROUP_MINUTES == 5


def test_a_spread_opened_together_is_one_group():
    g = groups()[("s1", "s2")]
    assert (g.adjusted, g.rolled) == (False, False)
    assert LG.shape(g) == "two legs · one bought, one sold"


def test_a_leg_added_while_the_group_is_open_marks_it_adjusted():
    g = groups()[("a1", "f1", "f2", "f3", "f4")]
    assert g.adjusted and not g.rolled
    assert LG.shape(g) == "five legs · two bought, three sold · adjusted"


def test_a_close_and_an_open_in_the_next_expiry_within_the_window_is_a_roll():
    g = groups()[("r1", "r2")]
    assert g.rolled and not g.adjusted
    assert LG.shape(g) == "two legs · none bought, two sold · rolled"


def test_unrelated_trades_never_group():
    keys = groups()
    assert ("u1",) not in {k for k in keys if len(k) > 1}
    for single in ("u1", "u2"):
        assert not any(single in k for k in keys if len(k) > 1), single


def test_a_trade_with_no_time_stays_single():
    no_time = {"s2"}
    got = LG.group_legs(TRIPS, EXPIRIES, timed=lambda t: t.trip_id not in no_time)
    assert not any("s1" in (x.trip_id for x in g.trips) and len(g.trips) > 1 for g in got)


def test_a_day_level_trade_at_midnight_is_never_grouped():
    from dataclasses import replace

    midnight = datetime.fromisoformat(f"{DAY}T00:00:00").replace(tzinfo=IST)
    day_level = [
        replace(t, entry_ts=midnight, exit_ts=midnight, holding_seconds=0)
        if t.trip_id in {"s1", "s2"}
        else t
        for t in TRIPS
    ]
    assert not LG.has_time(day_level[0])
    got = LG.group_legs(day_level, EXPIRIES)
    assert not any({"s1", "s2"} & {x.trip_id for x in g.trips} for g in got if len(g.trips) > 1)


# ---------- the trade list: a view, never a change ----------


def listing(**query):
    return TL.listing("risk", SF.record_context(TRIPS), query, EXPIRIES)


def test_the_list_offers_the_view_as_a_plain_link_and_unchanged_without_it():
    plain = listing()
    assert plain["positions"] is False
    assert "as=positions" in plain["positions_href"]
    assert listing(**{"as": "something-else"})["groups"] == plain["groups"]


def test_the_positions_view_groups_with_the_shape_and_the_groups_net():
    view = listing(**{"as": "positions"})
    assert view["positions"] is True
    assert "as=positions" not in view["positions_href"]
    titles = {g["title"]: g for g in view["groups"]}
    spread = next(g for t, g in titles.items() if "two legs · one bought, one sold" in t)
    assert spread["net"] == D("20") and spread["trade_count"] == 2
    four = next(g for t, g in titles.items() if "adjusted" in t)
    assert four["net"] == D("45") and four["trade_count"] == 5
    roll = next(g for t, g in titles.items() if "rolled" in t)
    assert roll["net"] == D("70") and roll["trade_count"] == 2
    singles = next(g for t, g in titles.items() if t == LG.SINGLES)
    assert {r["instrument"] for r in singles["trades"]} == {"FINNIFTY 20000 CE", "NIFTY 22050 PE"}


def test_the_view_moves_no_figure():
    plain, view = listing(), listing(**{"as": "positions"})
    assert view["shown"] == plain["shown"] == len(TRIPS)
    assert sum(g["net"] for g in view["groups"]) == sum(g["net"] for g in plain["groups"])
    assert sum(g["trade_count"] for g in view["groups"]) == len(TRIPS)


# ---------- the words, typed from comment 18642 (D9-signed by rikk, comment 18643) ----------

SHOW = "Show as positions"
BACK = "Show one trade per row"
NOTE = (
    "Option legs on the same underlying and expiry, opened within five minutes of each other, "
    "are shown together. A leg added while they were open marks the group adjusted; a close and "
    "an open in the next expiry within five minutes marks it rolled. Every figure is the same as "
    "one trade per row."
)


def test_the_headings_read_as_signed():
    view = listing(**{"as": "positions"})
    titles = [g["title"] for g in view["groups"]]
    assert "NIFTY · expiry 05 Mar 2026 · two legs · one bought, one sold" in titles
    assert "BANKNIFTY · expiry 12 Mar 2026 · two legs · none bought, two sold · rolled" in titles
    assert titles[-1] == "Single trades" == LG.SINGLES


def test_the_note_says_the_window_the_code_uses():
    assert "within five minutes" in NOTE and LG.GROUP_MINUTES == 5


def _text(html: str) -> str:
    import re

    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_the_trades_page_offers_the_view_and_shows_it_without_a_script(client, engine):
    from tests.helpers.trade_rows import tradebook
    from tests.helpers.upload import upload

    contract = "WIDGETOIL 19 NOV 5000 CALL"
    tail = "INTRADAY,MCX,Commodity,100"
    rows = tuple(
        line
        for i in range(3)
        for line in (
            f"2026-08-0{i + 1},10:00:00,{contract},BUY,{tail},10.00,1000.00,Traded",
            f"2026-08-0{i + 1},10:05:00,{contract},SELL,{tail},11.00,1100.00,Traded",
        )
    )
    assert upload(client, content=tradebook(rows)).status_code == 303
    plain = _text(client.get("/mirror/fact/risk/trades").text)
    assert SHOW in plain and BACK not in plain and NOTE not in plain
    page = client.get("/mirror/fact/risk/trades?as=positions")
    assert page.status_code == 200
    shown = _text(page.text)
    assert BACK in shown and NOTE in shown
    assert 'name="as" value="positions"' in page.text or "Show trades" not in shown
