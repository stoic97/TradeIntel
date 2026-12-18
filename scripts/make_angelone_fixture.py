"""Write the Angel One golden fixture, a made-up trade history workbook (TICKET-1282).

Laid out as Angel One's Trades and Charges -> Download Trade History is publicly described:
one sheet named TradesAndCharges, a preamble of label and value rows (the client code, the
download day, the period, a charges summary), a title row, the header on row 34, one row
per trade with its charges, a brokerage line per order with no quantity and no trade id,
and a note under the table. Every name, code, id and figure in it is made up.
Deterministic: the same bytes on every run.

    uv run python -m scripts.make_angelone_fixture
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from scripts.xlsx_fixture import Num
from scripts.xlsx_fixture import build as build_workbook

OUT = Path("data/fixtures/angelone_trades_sample.xlsx")
EXCEL_DAY_ZERO = date(1899, 12, 30)

PREAMBLE: list[list[str | Num]] = [
    ["ClientCode", "X000000"],
    ["DateOfDownload", "01-12-2026"],
    ["StartDate", "01-11-2026"],
    ["EndDate", "30-11-2026"],
    [],
    ["Charges Summary"],
    ["Total Trades", "7"],
    ["Total Charges", "0"],
    ["Total Trade Charges", "0"],
    ["Total Non Trade Charges", "0"],
    *[[] for _ in range(22)],
    ["TradeBook And Charges"],
]
HEADER: list[str | Num] = [
    "Scrip/Contract",
    "Buy/Sell",
    "Buy Price",
    "Sell Price",
    "Quantity",
    "Brokerage",
    "GST",
    "STT",
    "Sebi Tax",
    "Exchange Turnover Charges",
    "Stamp Duty",
    "Other Charges",
    "IPFT Charges",
    "Order Type",
    "Segment",
    "Exchange",
    "Order ID",
    "Trade ID",
    "Date",
]


def when(text: str) -> Num:
    """An Excel date-time serial: whole days since day zero, the time as the fraction."""
    at = datetime.fromisoformat(text)
    days = (at.date() - EXCEL_DAY_ZERO).days
    seconds = at.hour * 3600 + at.minute * 60 + at.second
    fraction = (Decimal(seconds) / Decimal(86400)).quantize(Decimal("0.0000000001"))
    return Num(str(days + fraction) if seconds else str(days))


# (contract, side, buy price, sell price, quantity, order type, segment, exchange,
#  order id, trade id, when). Charges columns are written as zero but for the brokerage line.
ROWS: list[tuple] = [
    # A1: a NIFTY call. Gross (125.40 - 110.00) x 65 = 1001.00
    ("OPTIDX NIFTY Nov 17 2026 24000.00 CE (BT)", "Buy", "110", "0", "65", "Carryforward",
     "FUTURES", "NSE", "O-101", "T-1001", "2026-11-10T09:30:00"),
    ("OPTIDX NIFTY Nov 17 2026 24000.00 CE (BT)", "Sell", "0", "125.4", "65", "Carryforward",
     "FUTURES", "NSE", "O-102", "T-1002", "2026-11-10T11:15:00"),
    # A2: a SENSEX put on BSE, closed in two sells. Gross 20 x 20.00 + 20 x (-19.50) = 10.00
    ("BSXOPT SENSEX Nov 19 2026 82500.00 PE (BT)", "Buy", "300", "0", "40", "Carryforward",
     "FUTURES", "BSE", "O-201", "T-2001", "2026-11-12T10:00:00"),
    ("BSXOPT SENSEX Nov 19 2026 82500.00 PE (BT)", "Sell", "0", "320", "20", "Carryforward",
     "FUTURES", "BSE", "O-202", "T-2002", "2026-11-12T10:30:00"),
    ("BSXOPT SENSEX Nov 19 2026 82500.00 PE (BT)", "Sell", "0", "280.5", "20", "Carryforward",
     "FUTURES", "BSE", "O-203", "T-2003", "2026-11-12T14:00:00"),
    # A3: a share, intraday. Gross 5 x (1490.20 - 1500.00) = -49.00
    ("RELIANCE-EQ", "Buy", "1500", "0", "5", "Intraday",
     "CAPITAL", "NSE", "O-301", "T-3001", "2026-11-13T09:40:00"),
    ("RELIANCE-EQ", "Sell", "0", "1490.2", "5", "Intraday",
     "CAPITAL", "NSE", "O-302", "T-3002", "2026-11-13T15:00:00"),
    # Refused: a date with no time of day (a time is never invented)
    ("OPTIDX NIFTY Nov 17 2026 24000.00 CE (BT)", "Buy", "100", "0", "65", "Carryforward",
     "FUTURES", "NSE", "O-401", "T-4001", "2026-11-13T00:00:00"),
    # Refused: a futures contract (no real futures row has been described, so not guessed)
    ("FUTIDX NIFTY Nov 24 2026 (BT)", "Buy", "24000", "0", "65", "Carryforward",
     "FUTURES", "NSE", "O-402", "T-4002", "2026-11-13T10:00:00"),
]  # fmt: skip

# The brokerage line Angel One writes per order: no quantity, no trade id. Not a trade.
BROKERAGE_LINE: tuple = (
    "OPTIDX NIFTY Nov 17 2026 24000.00 CE (BT)", "Buy", "0", "0", "0", "Carryforward",
    "FUTURES", "NSE", "O-101", "", "2026-11-10T00:00:00",
)  # fmt: skip

FOOTER: list[list[str | Num]] = [[], ["NOTE: Data Accurate Till", "01-12-2026"]]


def _row(r: tuple, brokerage: str = "0") -> list[str | Num]:
    contract, side, buy, sell, qty, kind, segment, exchange, order, trade, at = r
    return [
        contract,
        side,
        Num(buy),
        Num(sell),
        Num(qty),
        Num(brokerage),
        Num("0"),
        Num("0"),
        Num("0"),
        Num("0"),
        Num("0"),
        Num("0"),
        Num("0"),
        kind,
        segment,
        exchange,
        order,
        trade,
        when(at),
    ]


def rows(chosen: list[tuple] | None = None) -> list[list[str | Num]]:
    picked = chosen if chosen is not None else ROWS
    body = [_row(r) for r in picked]
    if BROKERAGE_LINE[8] in {r[8] for r in picked}:
        body.insert(1, _row(BROKERAGE_LINE, brokerage="20"))
    return [*PREAMBLE, HEADER, *body, *FOOTER]


def build(chosen: list[tuple] | None = None) -> bytes:
    """The workbook; `chosen` picks a subset of the rows, as a test needs."""
    return build_workbook(rows(chosen), sheet_name="TradesAndCharges")


if __name__ == "__main__":
    OUT.write_bytes(build())
    print(f"written: {OUT}")
