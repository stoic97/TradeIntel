"""TICKET-1304: Dhan Web's Global Transactions CSV, one row per contract per trading day, read.

Dhan Web: Statements & Reports -> Equity & F&O -> Global Transactions, a financial year and
dates, then CSV. Checked on a real account on 19 Dec 2026. Each row is one contract on one
day: what was bought and sold, and Dhan's own charges, item by item. There are no times and
no single fills. Every figure below is made up and worked by hand from the fixture
(scripts/make_dhan_global_fixture.py) before the reader was run.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts import make_dhan_global_fixture as fixture
from services.production.api import brokers
from services.production.api import scope_facts as SF
from services.production.ctr.adapters import table
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from services.shared.schemas.ctr_v1 import OptionType, Segment, Side

IST = ZoneInfo("Asia/Kolkata")
ADAPTER_ID = "dhan_global_v1"
REPO = Path(__file__).resolve().parents[3]


def adapter() -> oc.Adapter:
    found = oc.adapter_for(ADAPTER_ID)
    assert found is not None, "no Dhan Global Transactions reader in the registry"
    return found


def text() -> str:
    return pl.text_of(fixture.build())


def parsed():
    return adapter().parse(text().splitlines(), trader_id="t", raw_hash="0" * 64)


def plan(body: str | None = None) -> pl.ImportPlan:
    return pl.plan_import(
        body or text(),
        production=True,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


# ---------- gate 1: the file is read ----------


def test_the_csv_is_read_from_its_header_and_the_preamble_never_reaches_a_row():
    body = text()
    assert body.splitlines()[0] == ",".join(fixture.HEADER)
    for personal in ("Made Up Trader", "ZZZZ00000Z", "0000000000", "made.up@example.com"):
        assert personal not in body
    chosen = oc.select_adapter(body)
    assert chosen is not None and chosen.adapter_id == ADAPTER_ID


def test_the_windows_line_ends_of_a_real_download_read_the_same():
    crlf = pl.text_of(fixture.build(crlf=True))
    got = adapter().parse(crlf.splitlines(), trader_id="t", raw_hash="0" * 64)
    assert [f.fill_id for f in got.fills] == [f.fill_id for f in parsed().fills]


def test_each_row_becomes_its_buy_and_its_sell_at_the_days_values():
    fills = parsed().fills
    nifty = [f for f in fills if f.symbol == "NIFTY"]
    assert [(f.side, f.quantity, f.trade_value) for f in nifty] == [
        (Side.BUY, 65, Decimal("6500.00")),
        (Side.SELL, 65, Decimal("7150.00")),
    ]
    one = nifty[0]
    assert (one.segment, one.exchange, one.expiry, one.strike, one.option_type) == (
        Segment.OPT,
        "NSE",
        date(2026, 4, 9),
        Decimal("23000"),
        OptionType.CE,
    )
    assert one.price == Decimal("100")  # 6500.00 / 65
    crude = [f for f in fills if f.symbol == "CRUDEOILM"]
    assert {f.exchange for f in crude} == {"MCX"}


def test_a_row_with_one_side_gives_one_fill_and_every_row_is_accounted_for():
    got = parsed()
    bank = [f for f in got.fills if f.symbol == "BANKNIFTY"]
    assert [(f.side, f.ts.date()) for f in bank] == [
        (Side.BUY, date(2026, 4, 6)),
        (Side.SELL, date(2026, 4, 8)),
    ]
    # 6 trade rows, 2 summary lines under the table: 4 read, 2 refused, 2 not trades.
    assert got.rows_in == 8
    assert got.rows_read == 4
    reasons = [r.reason for r in got.rejected]
    assert reasons.count(table.NOT_A_TRADE) == 2
    assert any("scrip name" in r for r in reasons)
    assert any("nothing bought and nothing sold" in r for r in reasons)


def test_the_trips_are_the_figures_worked_by_hand():
    trips = {(t.symbol, t.strike): t for t in plan().trips}
    assert trips[("NIFTY", Decimal("23000"))].gross_pnl == Decimal("650.00")
    assert trips[("BANKNIFTY", Decimal("52000"))].gross_pnl == Decimal("-1500.00")
    assert trips[("CRUDEOILM", Decimal("6500"))].gross_pnl == Decimal("200.00")


def test_each_trip_carries_dhans_own_charges_for_its_rows():
    p = plan()
    by = {t.symbol: (t.fees, src) for t, src in zip(p.trips, p.trip_fees_source, strict=True)}
    assert by["NIFTY"] == (Decimal("57.00"), "statement")
    assert by["BANKNIFTY"] == (Decimal("59.07"), "statement")  # 25.08 opening + 33.99 closing
    assert by["CRUDEOILM"] == (Decimal("48.44"), "statement")


def test_a_row_is_never_read_twice():
    once = text()
    lines = once.splitlines()
    twice = "\n".join([*lines[:3], lines[1], *lines[3:]]) + "\n"  # NIFTY's row repeated
    p = plan(twice)
    nifty = [t for t in p.trips if t.symbol == "NIFTY"]
    assert len(nifty) == 1 and nifty[0].gross_pnl == Decimal("650.00")


def test_its_map_is_verified_and_names_global_transactions():
    fm = adapter().file_map()
    assert fm.verified and fm.broker == "Dhan"
    assert fm.wanted.broker_name == "Global Transactions"
    assert "Dhan" in oc.readable_brokers()


# ---------- gate 2: no times ----------


def test_a_day_level_trade_carries_its_day_and_no_time():
    for f in parsed().fills:
        local = f.ts.astimezone(IST)
        assert local.time() == time(0, 0)
    trips = [_mx_trip(t) for t in plan().trips]
    assert trips and not any(mx.has_times(t) for t in trips)


def test_time_of_day_facts_say_the_file_has_no_times_and_show_no_figure():
    trips = [_mx_trip(t) for t in plan().trips]
    ctx = SF.record_context(trips)
    for key in ("clock", "back-in", "down", "size"):
        assert SF._state(key, ctx) == "no-times", key


def test_a_record_with_times_is_unchanged():
    timed = datetime(2026, 4, 6, 9, 20, tzinfo=IST)
    trip = _mx_trip(plan().trips[0], entry=timed, exit_=timed.replace(hour=10))
    assert mx.has_times(trip)


# ---------- gate 3: the guide, and gate 5: the words D9-signed (comments 18614, 18615) ----------

NO_TIMES = "Your file gives each trade its day and not its time, so this isn't counted."
"""The sentence signed on 1304, without its broker clause: from 1464 no template names a broker
in a missing-field state; the tag names the field (scope_map.state_missing)."""


def test_the_no_times_state_says_the_signed_sentence():
    for path in ("scope/_state.html", "scope/cards/_state.html"):
        body = (REPO / "services/production/api/templates" / path).read_text(encoding="utf-8")
        assert NO_TIMES in body and "f.missing" in body, path
        assert "Dhan" not in body, path


def test_the_dhan_guide_sends_him_to_global_transactions():
    dhan = brokers.BY_KEY["dhan"]
    assert dhan.open_url == "https://journal.dhan.co/Statements-And-Reports/equity-fno/global"
    # Changed by hand for TICKET-1457: Journal by Dhan is opened first, then Global Transactions.
    assert len(dhan.steps) == 4
    assert "Journal by Dhan" in dhan.steps[0]
    assert "Global Transactions" in dhan.steps[1]
    assert "no download" not in dhan.note.lower()
    assert "TRADE_HISTORY_CSV" in dhan.note
    assert dhan.connect_line == "Connect · paste a Dhan token each day"


# ---------- helpers ----------


def _mx_trip(t, entry=None, exit_=None) -> mx.Trip:
    start = entry or t.entry_ts
    end = exit_ or t.exit_ts
    return mx.Trip(
        f"{t.symbol}-{t.strike}",
        t.symbol,
        t.entry_ts.astimezone(IST).date().isoformat(),
        start,
        end,
        int((end - start).total_seconds()),
        t.gross_pnl - t.fees,
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        gross=t.gross_pnl,
    )
