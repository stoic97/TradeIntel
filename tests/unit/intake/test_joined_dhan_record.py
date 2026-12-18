"""One Dhan record from both Dhan files.

Dhan gives two downloads: the trade-level file (``TRADE_HISTORY_CSV_…``, one row per trade
with its time) and Global Transactions (one row per contract per day, Dhan's own charges, no
times; TICKET-1304). A trader may have both. They are read as one record: for a day both
cover, the trade-level file's trades are used and that day's Global rows are set aside with
their reason; a day only in Global keeps its day-level trades, with no times; a position
opened in one file and closed in the other is one trade.

Every figure below is made up and worked by hand before the code was run.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal

from services.production.api import brokers
from services.production.ctr.adapters import dhan_global, dhan_tradebook
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

TRADE_HEADER = ",".join(dhan_tradebook.HEADER)
TRADE_ROWS = [
    # Day A, 6 Apr, in both files: NIFTY 23000 CALL (9 Apr), bought 10:00 at 100.00 and sold
    # 11:00 at 110.00, 65 units. Gross (110.00 - 100.00) x 65 = 650.00.
    "2026-04-06,10:00:00,NIFTY 09 APR 23000 CALL,BUY,INTRADAY,NSE,Derivative,65,100.00,6500.00,"
    "Traded",
    "2026-04-06,11:00:00,NIFTY 09 APR 23000 CALL,SELL,INTRADAY,NSE,Derivative,65,110.00,"
    "7150.00,Traded",
    # Day C, 8 Apr, only here: NIFTY 23500 CALL (16 Apr) bought 14:00 at 50.00, carried.
    "2026-04-08,14:00:00,NIFTY 16 APR 23500 CALL,BUY,MARGIN,NSE,Derivative,65,50.00,3250.00,Traded",
]


def _global(rows: list[tuple[str, ...]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    out.write(",".join(dhan_global.HEADER) + "\n")  # Dhan writes its header unquoted
    for row in rows:
        writer.writerow(row)
    out.write("Net P&L,1.00,Brokerage,1.00,Gross P&L,1.00,Total Charges,1.00\n")
    return out.getvalue()


GLOBAL_ROWS = [
    # Day A, 6 Apr: the same trade, as Dhan's day row. Set aside: the trade-level file has it.
    ("06 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23000 CE", "NSE", "800001", "65",
     "6500.00", "65", "7150.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
     "640.00"),
    # Day B, 7 Apr, only here: NIFTY 23100 CE (9 Apr), bought 3250.00 and sold 3900.00 for 65
    # units, so 50.00 in and 60.00 out. Gross 650.00. Dhan's charges 5.00 + 0.90 + 2.00 +
    # 0.01 + 0.09 + 2.00 + 0.00 = 10.00.
    ("07 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23100 CE", "NSE", "800002", "65",
     "3250.00", "65", "3900.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
     "640.00"),
    # Day D, 9 Apr, only here: day C's 23500 CALL sold, 3900.00 for 65 units, so 60.00 out.
    # The trade opened in the trade-level file: gross (60.00 - 50.00) x 65 = 650.00.
    ("09 Apr 2026 00:00:00", "OPT NIFTY 16 Apr 2026 23500 CE", "NSE", "800003", "0", "0.00",
     "65", "3900.00", "3.00", "0.54", "1.50", "0.01", "0.00", "0.95", "0.00", "3894.00"),
]  # fmt: skip

TRADE_TEXT = "\n".join([TRADE_HEADER, *TRADE_ROWS]) + "\n"
GLOBAL_TEXT = pl.text_of(_global(GLOBAL_ROWS).encode())  # as an upload is read
# Typed from the D9 request on the ticket (comment 18648, signed in 18649).
COVERED = "Set aside: your trade-by-trade Dhan file has this day's trades."
NOTE = (
    "This file gives each trade its day and Dhan's own charges, but not its time. If you also "
    "have a file named TRADE_HISTORY_CSV_<client>_<from>_<to>, drop both together: for the "
    "days it covers, its times are used."
)


def _plan(text: str) -> pl.ImportPlan:
    return pl.plan_import(
        text,
        production=True,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


def _joined() -> str:
    return pl.combine([TRADE_TEXT, GLOBAL_TEXT])


# ---------- gate 1: both files land in one record ----------


def test_the_two_dhan_files_read_together_make_one_record():
    plan = _plan(_joined())
    assert plan.outcome is not s.ImportOutcome.REJECTED
    assert plan.adapter_id == "dhan_joined_v1"
    days = sorted({t.entry_ts.astimezone(mx._INDIA).date() for t in plan.trips})
    assert days == [date(2026, 4, 6), date(2026, 4, 7), date(2026, 4, 8)]
    assert [t.gross_pnl for t in plan.trips] == [Decimal("650.00")] * 3


def test_either_order_gives_the_same_record():
    one = _plan(pl.combine([TRADE_TEXT, GLOBAL_TEXT]))
    two = _plan(pl.combine([GLOBAL_TEXT, TRADE_TEXT]))

    def key(p: pl.ImportPlan) -> list[tuple]:
        return sorted((t.symbol, t.entry_ts, t.exit_ts, t.gross_pnl) for t in p.trips)

    assert key(one) == key(two)


def test_a_record_of_one_dhan_file_keeps_the_other_when_it_arrives():
    """One after the other: the record's Global file is read with a new trade-level file."""
    assert pl.files_kept([GLOBAL_TEXT], TRADE_TEXT) == [0]
    assert pl.files_kept([TRADE_TEXT], GLOBAL_TEXT) == [0]


def test_a_newer_download_of_the_same_format_still_replaces_the_older():
    assert pl.files_kept([GLOBAL_TEXT, TRADE_TEXT], TRADE_TEXT) == [0]


# ---------- gate 2: the trade-level file wins the day both cover ----------


def test_a_day_both_files_cover_is_read_from_the_trade_level_file():
    plan = _plan(_joined())
    on_a = [t for t in plan.trips if t.entry_ts.astimezone(mx._INDIA).date() == date(2026, 4, 6)]
    assert len(on_a) == 1, "the day was counted twice"
    assert on_a[0].entry_ts.astimezone(mx._INDIA).strftime("%H:%M") == "10:00"


def test_that_days_global_row_is_set_aside_with_its_reason():
    plan = _plan(_joined())
    set_aside = [r for r in plan.rows if r.status == "EXCLUDED" and r.reason == COVERED]
    assert len(set_aside) == 1
    assert "06 Apr 2026" in set_aside[0].raw_text
    # Dhan's own summary line under its table is still the broker's own line.
    assert any(r.status == "EXCLUDED" and r.reason.startswith("Not a trade") for r in plan.rows)


# ---------- gate 3: a day only in Global keeps its day-level trade, with no times ----------


def test_a_day_only_in_global_keeps_its_trade_its_charges_and_no_times():
    plan = _plan(_joined())
    on_b = [t for t in plan.trips if t.entry_ts.astimezone(mx._INDIA).date() == date(2026, 4, 7)]
    assert len(on_b) == 1
    assert on_b[0].gross_pnl == Decimal("650.00")
    assert on_b[0].fees == Decimal("10.00")
    assert not mx.has_times(on_b[0])


def test_a_trade_level_days_trade_keeps_its_times():
    plan = _plan(_joined())
    on_a = next(
        t for t in plan.trips if t.entry_ts.astimezone(mx._INDIA).date() == date(2026, 4, 6)
    )
    assert mx.has_times(on_a)


# ---------- gate 4: a position carried across the formats is one trade ----------


def test_a_position_opened_in_one_file_and_closed_in_the_other_is_one_trade():
    plan = _plan(_joined())
    carried = [t for t in plan.trips if t.strike == Decimal("23500")]
    assert len(carried) == 1
    trip = carried[0]
    assert trip.entry_ts.astimezone(mx._INDIA).date() == date(2026, 4, 8)
    assert trip.exit_ts.astimezone(mx._INDIA).date() == date(2026, 4, 9)
    assert trip.gross_pnl == Decimal("650.00")
    assert not plan.open_positions


def test_a_trade_with_one_side_at_no_time_is_never_shown_a_time():
    """Its close came from the day-level file, so the close has no time: nothing that needs a
    time of day may read it, not even its open's time."""
    plan = _plan(_joined())
    trip = next(t for t in plan.trips if t.strike == Decimal("23500"))
    assert not mx.has_times(trip)


def test_no_trade_or_row_is_lost_or_counted_twice():
    plan = _plan(_joined())
    data_lines = [line for line in _joined().splitlines()[1:] if line.strip()]
    assert len(plan.rows) == len(data_lines)
    parsed = [r for r in plan.rows if r.status == "PARSED"]
    assert len(parsed) == len(TRADE_ROWS) + 2  # the two Global rows not covered
    assert len(plan.trips) == 3


# ---------- gate 5: no single-format record changes ----------


def test_one_format_alone_reads_exactly_as_before():
    assert oc.select_adapter(TRADE_TEXT).adapter_id == dhan_tradebook.FORMAT_ID
    assert oc.select_adapter(GLOBAL_TEXT).adapter_id == dhan_global.FORMAT_ID
    assert pl.combine([TRADE_TEXT]) == TRADE_TEXT
    assert pl.combine([GLOBAL_TEXT]) == GLOBAL_TEXT
    alone = _plan(GLOBAL_TEXT)
    assert alone.adapter_id == dhan_global.FORMAT_ID
    assert [t.fees for t in alone.trips] == [Decimal("10.00")] * 2


def test_two_trade_level_files_still_combine_under_their_own_header():
    combined = pl.combine([TRADE_TEXT, TRADE_TEXT])
    assert combined.splitlines()[0] == TRADE_HEADER
    assert oc.select_adapter(combined).adapter_id == dhan_tradebook.FORMAT_ID


# ---------- the guide says both can be dropped together ----------


def test_the_dhan_guide_says_both_files_can_be_dropped_together():
    assert brokers.BY_KEY["dhan"].note == NOTE
