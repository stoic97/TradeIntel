"""TICKET-1285: an option held to expiry with no closing row is a trade closed at expiry.

A broker's tradebook has no row for an option left to expire, so reconstruction used to leave
it "open at the end of the history" and every page dropped it: a bought option that expired
worthless lost its whole premium and Scope showed nothing.

Now, when an option's expiry is before the last day the file covers and no fill closes it, it is
a round trip "held to expiry": out on the expiry day at 15:30 IST, at the settlement value per
unit, worked from the underlying's close that day (CE max(0, close - strike), PE max(0, strike -
close)). The close is a plain stored value handed to reconstruction, which fetches nothing. With
no close held it is "held to expiry, settlement not known yet": counted, said on the import
check, never open, never priced at 0.

Every figure below is made up and worked by hand in the comment beside it, before the run.
"""

from __future__ import annotations

import hashlib
import inspect
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, select

from services.production.ctr import reconstruct as rc
from services.production.ctr.adapters import dhan_tradebook, groww_orders
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session, run_migrations
from services.shared.schemas.ctr_v1 import Direction, Fill, OptionType, Segment, Side
from tests.helpers.upload import _two_days, upload

IST = timezone(timedelta(hours=5, minutes=30))


def need(obj, name: str):
    """The thing this ticket adds, or a failed assertion that says it is missing (never an
    AttributeError the RED run could be mistaken for)."""
    assert hasattr(obj, name), f"{getattr(obj, '__name__', obj)} has no {name} yet"
    return getattr(obj, name)


def recon(fills, **kw):
    assert "closes" in inspect.signature(rc.reconstruct).parameters, (
        "reconstruct takes no closes yet"
    )
    return rc.reconstruct(fills, **kw)


def opt(side, qty, value, when, *, strike=23000, kind=OptionType.CE, expiry=date(2026, 3, 3)):
    return Fill(
        trader_id="T",
        broker="dhan",
        ts=when,
        side=side,
        quantity=qty,
        price=Decimal(value) / qty,
        trade_value=Decimal(value),
        raw_hash="a" * 64,
        exchange="NSE",
        segment=Segment.OPT,
        symbol="NIFTY",
        expiry=expiry,
        option_type=kind,
        strike=Decimal(strike),
    )


BOUGHT_AT = datetime(2026, 3, 2, 10, 0, tzinfo=IST)
# A round trip on another contract, two days after the expiry: the file covers to 5 Mar.
LATER = [
    opt(Side.BUY, 65, 650, datetime(2026, 3, 5, 10, 0, tzinfo=IST), expiry=date(2026, 3, 10)),
    opt(Side.SELL, 65, 715, datetime(2026, 3, 5, 11, 0, tzinfo=IST), expiry=date(2026, 3, 10)),
]
EXPIRY_CLOSE = datetime(2026, 3, 3, 15, 30, tzinfo=IST)


def held(trips):
    return [t for t in trips if t.expiry == date(2026, 3, 3)]


# ---------- gate 1: a held option becomes a trip, settled at the underlying's close ----------


def test_a_bought_call_in_the_money_settles_at_close_minus_strike():
    # Bought 65 of the 23000 CE for 6500. NIFTY closed 23040 on 3 Mar:
    # settlement 23040 - 23000 = 40 a unit, 40 x 65 = 2600 back; gross 2600 - 6500 = -3900.
    # R: -3900 / 6500 premium = -0.6.
    r = recon(
        [opt(Side.BUY, 65, 6500, BOUGHT_AT), *LATER],
        closes={("NIFTY", date(2026, 3, 3)): Decimal("23040")},
    )
    [t] = held(r.round_trips)
    assert t.direction is Direction.LONG
    assert t.exit_ts == EXPIRY_CLOSE
    assert t.exit_price == Decimal(40)
    assert t.gross_pnl == Decimal(-3900)
    assert t.r_multiple == Decimal("-0.6")
    assert need(t, "held_to_expiry") is True
    assert len(t.fill_ids) == 1, "the entry's fill only: no row closes it"
    assert r.open_positions == []


def test_a_bought_put_out_of_the_money_loses_the_whole_premium():
    # Bought 65 of the 23000 PE for 1950. NIFTY closed 23040, above the strike:
    # settlement max(0, 23000 - 23040) = 0; gross 0 - 1950 = -1950, R = -1.
    r = recon(
        [opt(Side.BUY, 65, 1950, BOUGHT_AT, kind=OptionType.PE), *LATER],
        closes={("NIFTY", date(2026, 3, 3)): Decimal("23040")},
    )
    [t] = held(r.round_trips)
    assert t.exit_price == Decimal(0)
    assert t.gross_pnl == Decimal(-1950)
    assert t.r_multiple == Decimal(-1)
    assert need(t, "held_to_expiry") is True


def test_a_sold_put_keeps_its_direction_and_pays_the_settlement():
    # Sold 65 of the 23000 PE for 1950. NIFTY closed 22980, below the strike:
    # settlement 23000 - 22980 = 20 a unit, 20 x 65 = 1300 paid back; gross 1950 - 1300 = 650.
    r = recon(
        [opt(Side.SELL, 65, 1950, BOUGHT_AT, kind=OptionType.PE), *LATER],
        closes={("NIFTY", date(2026, 3, 3)): Decimal("22980")},
        short_options=True,
    )
    [t] = held(r.round_trips)
    assert t.direction is Direction.SHORT
    assert t.exit_price == Decimal(20)
    assert t.gross_pnl == Decimal(650)
    assert t.exit_ts == EXPIRY_CLOSE


def test_under_ctr_v1_a_sold_option_held_to_expiry_is_refused_and_counted_never_open():
    r = recon(
        [opt(Side.SELL, 65, 1950, BOUGHT_AT, kind=OptionType.PE), *LATER],
        closes={("NIFTY", date(2026, 3, 3)): Decimal("22980")},
    )
    assert held(r.round_trips) == []
    assert len(r.skipped) == 1 and r.skipped[0].quantity == 65
    assert r.open_positions == []


def test_a_partly_closed_option_settles_only_what_was_left():
    # Bought 130 for 13000, sold 65 for 7150 on 2 Mar (a trip of its own). The other 65, worth
    # 6500 of the purchase, are held: closed 23040, so 40 x 65 = 2600 back; gross -3900.
    r = recon(
        [
            opt(Side.BUY, 130, 13000, BOUGHT_AT),
            opt(Side.SELL, 65, 7150, BOUGHT_AT + timedelta(hours=1)),
            *LATER,
        ],
        closes={("NIFTY", date(2026, 3, 3)): Decimal("23040")},
    )
    settled = [t for t in held(r.round_trips) if getattr(t, "held_to_expiry", False)]
    assert len(settled) == 1
    assert settled[0].quantity == 65 and settled[0].gross_pnl == Decimal(-3900)


# ---------- gate 2: no close held -- counted apart, never open, never 0 ----------


def test_with_no_close_held_it_is_held_to_expiry_settlement_not_known_yet():
    r = recon([opt(Side.BUY, 65, 6500, BOUGHT_AT), *LATER], closes={})
    assert held(r.round_trips) == [], "never priced at 0 by assumption"
    assert r.open_positions == [], "never shown as open"
    [h] = need(r, "held_unsettled")
    assert h.quantity == 65 and h.expiry == date(2026, 3, 3)
    assert h.reason == "held to expiry, settlement not known yet"


def test_reconstruction_fetches_nothing_and_reads_nothing():
    source = Path(rc.__file__).read_text(encoding="utf-8")
    for word in ("services.production.market", "services.shared.market", "sqlalchemy", "requests"):
        assert word not in source, word
    assert "closes" in inspect.signature(rc.reconstruct).parameters


# ---------- gate 3: an expiry on or after the file's last day stays open ----------


def test_an_expiry_on_the_files_last_day_stays_open():
    on_last = [
        opt(Side.BUY, 65, 6500, BOUGHT_AT, expiry=date(2026, 3, 5)),
        *LATER,
    ]
    r = recon(on_last, closes={("NIFTY", date(2026, 3, 5)): Decimal("23040")})
    assert len(r.open_positions) == 1 and need(r, "held_unsettled") == []
    assert not [t for t in r.round_trips if t.expiry == date(2026, 3, 5)]


def test_an_expiry_after_the_files_last_day_stays_open():
    r = recon(
        [opt(Side.BUY, 65, 6500, BOUGHT_AT, expiry=date(2026, 3, 10)), *LATER[:1]],
        closes={("NIFTY", date(2026, 3, 10)): Decimal("23040")},
    )
    assert len(r.open_positions) == 1 and need(r, "held_unsettled") == []


# ---------- gate 5: the goldens change only where a position was held to expiry ----------

DHAN = Path("data/fixtures/dhan_tradebook_sample.csv")
GROWW = Path("data/fixtures/groww_orders_sample.xlsx")


def _dhan():
    raw = hashlib.sha256(DHAN.read_bytes()).hexdigest()
    return dhan_tradebook.parse(DHAN, trader_id="FIXTURE", raw_hash=raw)


def test_dhans_two_crude_options_left_past_expiry_are_held_not_open():
    """The fixture's last day is 29 Dec; its crude options expired 17 Jun with 60 CE 6000 bought
    and 15 PE 6100 sold still on. No crude close is held, so both are settlement not known yet."""
    parsed = _dhan()
    r = recon(parsed.fills, fees_available=parsed.fees_available, closes={})
    assert r.open_positions == []
    assert sorted((h.contract_key, h.quantity) for h in need(r, "held_unsettled")) == [
        ("MCX|OPT|CRUDEOIL|2026-06-17|CE|6000", 60),
        ("MCX|OPT|CRUDEOIL|2026-06-17|PE|6100", 15),
    ]


def test_dhans_crude_options_with_a_made_up_close_are_worked_by_hand():
    # Made-up crude close on 17 Jun: 6012.5.
    # CE 6000, long 60: bought 100 for 5000, sold 40; the 60 left carry 5000 x 60/100 = 3000.
    #   settlement 6012.5 - 6000 = 12.5, x 60 = 750 back; gross 750 - 3000 = -2250.
    # PE 6100, short 15: bought 10 for 400, sold 25 for 1125; the flip's 15 carry 1125 x 15/25 = 675.
    #   settlement 6100 - 6012.5 = 87.5, x 15 = 1312.5 paid; gross 675 - 1312.5 = -637.5.
    parsed = _dhan()
    without = recon(parsed.fills, closes={}, short_options=True)
    with_close = recon(
        parsed.fills,
        closes={("CRUDEOIL", date(2026, 6, 17)): Decimal("6012.5")},
        short_options=True,
    )
    settled = {
        (t.option_type.value, t.direction.value): t
        for t in with_close.round_trips
        if getattr(t, "held_to_expiry", False)
    }
    assert set(settled) == {("CE", "LONG"), ("PE", "SHORT")}
    assert settled[("CE", "LONG")].gross_pnl == Decimal(-2250)
    assert settled[("CE", "LONG")].quantity == 60
    assert settled[("PE", "SHORT")].gross_pnl == Decimal("-637.5")
    assert settled[("PE", "SHORT")].quantity == 15
    # Every other trip is the same trip, figure for figure.
    others = [t for t in with_close.round_trips if not getattr(t, "held_to_expiry", False)]
    assert [(t.trip_id, t.gross_pnl) for t in others] == [
        (t.trip_id, t.gross_pnl) for t in without.round_trips
    ]


def test_growws_options_expire_after_its_last_day_so_nothing_is_held():
    content = GROWW.read_bytes()
    parsed = groww_orders.parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    r = recon(parsed.fills, closes={})
    assert need(r, "held_unsettled") == []
    assert not [t for t in r.round_trips if getattr(t, "held_to_expiry", False)]


def test_the_reading_says_it_reads_files_differently_now():
    assert rc.RECONSTRUCTION_VERSION == "3"


# ---------- the upload: a stored close in, the trade out, the page says it ----------

# WIDGETOIL 14 OCT 5000 PUT, 100 bought on 14 Oct for 2000; the file runs to 15 Oct.
HELD_ROW = (
    "2026-10-14,09:45:00,WIDGETOIL 14 OCT 5000 PUT,BUY,INTRADAY,MCX,Commodity,100,20.00,2000.00,"
    "Traded\n"
)


def _store_close(engine, underlying: str, day: str, close: str) -> None:
    Close = need(m, "UnderlyingClose")
    with make_session(engine) as sess:
        sess.add(
            Close(underlying=underlying, day=day, close=close, source="made up", fetched_on=day)
        )
        sess.commit()


def _held_trip(engine):
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Trip).where(m.Trip.symbol == "WIDGETOIL")).all()
        return [r for r in rows if getattr(r, "held_to_expiry", None)]


def _import_check(engine) -> str:
    """The import check's own route: a clean upload now lands on home, not on it."""
    with make_session(engine) as sess:
        return f"/imports/{sess.scalars(select(m.Import.id)).one()}"


def _readable(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_an_upload_reads_the_stored_close_and_keeps_the_trade(client, engine):
    # Close 4990 on 14 Oct: settlement 5000 - 4990 = 10 a unit, x 100 = 1000 back;
    # gross 1000 - 2000 = -1000.
    _store_close(engine, "WIDGETOIL", "2026-10-14", "4990")
    assert upload(client, content=_two_days() + HELD_ROW.encode()).status_code == 303
    [trip] = _held_trip(engine)
    assert trip.exit_price == Decimal(10)
    assert trip.gross == Decimal(-1000)
    assert trip.exit_ts.astimezone(IST) == datetime(2026, 10, 14, 15, 30, tzinfo=IST)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.OpenPosition)).all() == []


def test_the_trade_card_says_held_to_expiry(client, engine):
    _store_close(engine, "WIDGETOIL", "2026-10-14", "4990")
    upload(client, content=_two_days() + HELD_ROW.encode())
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal)
            .where(m.Journal.period_start == "2026-10-14")
            .order_by(m.Journal.version_no.desc())
        ).first()
        assert journal is not None
        journal_id = journal.id
    html = client.get(f"/journals/{journal_id}").text
    # The trade cards, each up to the next: "Held to expiry" on the held trade's card, and on no
    # other. TICKET-1240 also lists it once under "From your file" (the catalogue's T10 label),
    # as a line that opens that same card.
    cards = re.split(r'(?=<(?:form|div) class="card journal-trade")', html)[1:]
    # Read on the card's head line: "How did it end?" (asked first since TICKET-1389) offers
    # "Held to expiry" as one of its chips on any card that asks it.
    held = [c for c in cards if "Held to expiry" in _readable(c.split("</p>")[0])]
    assert len(held) == 1, "on the held trade's card, and only there"
    held_id = re.search(r'id="(trade-[^"]+)"', held[0]).group(1)
    listed = re.findall(r'href="[^"]*#([^"]+)"[^>]*>[^<]*Held to expiry', html)
    assert listed == [held_id], "listed once, opening the held trade"


def test_with_no_close_stored_the_import_check_counts_it_and_never_says_open(client, engine):
    sent = upload(client, content=_two_days() + HELD_ROW.encode())
    assert sent.status_code == 303
    said = _readable(client.get(_import_check(engine)).text)
    assert "Held to expiry, settlement not known yet 1 position" in said
    for word in ("open at", "still open", "open position"):
        assert word not in said.lower(), word
    assert _held_trip(engine) == []
    with make_session(engine) as sess:
        stored = sess.scalars(select(m.OpenPosition.description)).all()
        assert stored == ["held to expiry, settlement not known yet"]
        assert not [t for t in sess.scalars(select(m.Trip)).all() if t.exit_price == 0], (
            "never priced at 0"
        )


def test_a_clean_upload_says_nothing_about_expiry(client, engine):
    assert upload(client, content=_two_days()).status_code == 303
    said = _readable(client.get(_import_check(engine)).text)
    assert "expiry" not in said.lower()


# ---------- gate 4: no brokerage on the settlement side; exercise STT not invented ----------


def test_the_settlement_side_pays_no_brokerage_and_no_exit_charges(client, engine):
    # The entry is one buy of 2000 premium on MCX options (rates.yaml rows 36, 61, 76, 92):
    #   exchange 2000 x 0.000418 = 0.836; stamp 2000 x 0.00003 = 0.06; SEBI 2000 x 0.000001 = 0.002
    #   brokerage, Dhan's plan: 20 for the one order (a closed trade pays 40, one per side)
    #   GST 0.18 x (20 + 0.836 + 0.002) = 3.75084
    #   total 0.836 + 0.06 + 0.002 + 20 + 3.75084 = 24.64884. No CTT: there is no sell.
    _store_close(engine, "WIDGETOIL", "2026-10-14", "4990")
    upload(client, content=_two_days() + HELD_ROW.encode())
    [trip] = _held_trip(engine)
    with make_session(engine) as sess:
        parts = {
            c.component: c.amount
            for c in sess.scalars(select(m.TripCharge).where(m.TripCharge.trip_row_id == trip.id))
        }
    assert parts["BROKERAGE"] == Decimal(20)
    assert parts["EXCHANGE"] == Decimal("0.836")
    assert "CTT" not in parts and "STT" not in parts
    assert trip.fees == Decimal("24.64884")


def test_the_charges_line_says_exercise_stt_is_not_included(client, engine):
    _store_close(engine, "WIDGETOIL", "2026-10-14", "4990")  # in the money: 10 a unit
    upload(client, content=_two_days() + HELD_ROW.encode())
    said = _readable(client.get("/mirror").text)
    assert (
        "Exercise STT on 1 option held to expiry in the money is not included: "
        "the rate table has no row for it." in said
    )


def test_out_of_the_money_there_is_no_exercise_and_no_line(client, engine):
    _store_close(engine, "WIDGETOIL", "2026-10-14", "5010")  # above the strike: worth 0
    upload(client, content=_two_days() + HELD_ROW.encode())
    [trip] = _held_trip(engine)
    assert trip.exit_price == Decimal(0) and trip.gross == Decimal(-2000)
    assert "Exercise STT" not in _readable(client.get("/mirror").text)


# ---------- the stored source: daily closes kept by the market sync, off the web app ----------


class DailyFyers:
    """Answers ``history`` with one candle a day, stamped at the day's start in IST."""

    def __init__(self, closes: dict[str, dict[date, float]]):
        self.closes, self.asked = closes, []

    def history(self, data):
        self.asked.append(data)
        days = self.closes.get(data["symbol"])
        if days is None:
            return {"s": "error", "message": "Invalid symbol provided"}
        lo, hi = int(data["range_from"]), int(data["range_to"])
        candles = []
        for d, close in sorted(days.items()):
            at = int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())
            if lo <= at <= hi:
                candles.append([at, close, close, close, close, 0])
        return {"s": "ok", "candles": candles}


def _db():
    engine = create_engine("sqlite:///:memory:")
    run_migrations(engine)
    return make_session(engine)


def test_the_sync_keeps_each_index_close_once_and_never_today():
    from services.production.market import sync

    keep = need(sync, "keep_closes")
    broker = DailyFyers(
        {
            "NSE:NIFTY50-INDEX": {
                date(2026, 3, 2): 22010.5,
                date(2026, 3, 3): 22040.25,
                date(2026, 3, 6): 22100.0,
            },
            "NSE:NIFTYBANK-INDEX": {date(2026, 3, 3): 48000.0},
            "BSE:SENSEX-INDEX": {},
        }
    )
    with _db() as sess:
        keep(sess, broker, today=date(2026, 3, 6), since=date(2026, 3, 1))
        keep(sess, broker, today=date(2026, 3, 7), since=date(2026, 3, 1))
        rows = sess.scalars(select(m.UnderlyingClose)).all()
        kept = sorted((r.underlying, r.day, r.close) for r in rows)
    assert kept == [
        ("BANKNIFTY", "2026-03-03", "48000"),
        ("NIFTY", "2026-03-02", "22010.5"),
        ("NIFTY", "2026-03-03", "22040.25"),
        ("NIFTY", "2026-03-06", "22100"),
    ]
    assert all(a["resolution"] == "D" for a in broker.asked)
    first_run = [a for a in broker.asked if a["symbol"] == "NSE:NIFTY50-INDEX"][0]
    assert datetime.fromtimestamp(int(first_run["range_to"]), IST).date() < date(2026, 3, 6), (
        "today's session is never asked for"
    )


def test_the_upload_route_reads_closes_and_never_names_a_fetch():
    source = Path("services/production/api/routes_upload.py").read_text(encoding="utf-8")
    assert "closes" in source
    for word in ("fyers", "history(", "bar_figures", "keep_closes"):
        assert word not in source, word


def test_a_held_option_still_counts_as_entered_that_day(client, engine):
    """A day's first entry counts anything entered that day (974): an option held to expiry
    with its settlement not known is no longer open, and its 09:45 entry still counts."""
    from services.production.mirror import loader

    upload(client, content=_two_days() + HELD_ROW.encode())
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        entries = loader.open_entries_for(sess, imp)
    assert [(day, at.strftime("%H:%M")) for day, at in entries] == [("2026-10-14", "09:45")]
