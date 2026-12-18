"""Write the Upstox golden fixture, a made-up trade report workbook (TICKET-1282).

Laid out as Upstox's Reports -> Trade -> Download XLSX is publicly described: a ten-row
preamble (a title, the client's code and name, the report's period, when it was made),
the header on row 11, one row per execution, and a note under the last row. Every name,
code, number and figure in it is made up. Deterministic: the same bytes on every run.

    uv run python -m scripts.make_upstox_fixture
"""

from __future__ import annotations

from pathlib import Path

from scripts.xlsx_fixture import Num
from scripts.xlsx_fixture import build as build_workbook

OUT = Path("data/fixtures/upstox_trades_sample.xlsx")

PREAMBLE: list[list[str | Num]] = [
    ["Trade Report"],
    [],
    ["UCC", "000000"],
    ["Name", "Sample Trader"],
    ["PAN", "XXXXX0000X"],
    [],
    ["Report Time Period", "01-11-2026 to 30-11-2026"],
    ["Generated On", "01-12-2026"],
    [],
    [],
]
HEADER: list[str | Num] = [
    "Date",
    "Company",
    "Amount",
    "Exchange",
    "Segment",
    "Scrip Code",
    "Instrument Type",
    "Strike Price",
    "Expiry",
    "Trade Num",
    "Trade Time",
    "Side",
    "Quantity",
    "Price",
]

# (date, company, amount, exchange, segment, scrip code, instrument type, strike, expiry,
#  trade num, trade time, side, quantity, price). A date given as Num is an Excel serial.
ROWS: list[tuple] = [
    # U1: a NIFTY call bought and sold the same morning. Gross (135.25 - 120.50) x 65 = 958.75
    ("11-11-2026", "NIFTY", "7832.5", "FON", "FO", "NIFTY", "European Call", "24000",
     "17-11-2026", "1001", "09:20:15", "Buy", "65", "120.5"),
    ("11-11-2026", "NIFTY", "8791.25", "FON", "FO", "NIFTY", "European Call", "24000",
     "17-11-2026", "1002", "10:05:40", "Sell", "65", "135.25"),
    # U2: a NIFTY put bought in two fills in one second, sold in one. Gross
    # 11713.00 - (6337.50 + 6402.50) = -1027.00
    ("11-11-2026", "NIFTY", "6337.5", "FON", "FO", "NIFTY", "European Put", "23800",
     "17-11-2026", "1003", "11:00:01", "Buy", "65", "97.5"),
    ("11-11-2026", "NIFTY", "6402.5", "FON", "FO", "NIFTY", "European Put", "23800",
     "17-11-2026", "1004", "11:00:01", "Buy", "65", "98.5"),
    ("11-11-2026", "NIFTY", "11713", "FON", "FO", "NIFTY", "European Put", "23800",
     "17-11-2026", "1005", "13:30:00", "Sell", "130", "90.1"),
    # U3: a SENSEX call on BSE, written with BSE's own code BSX. Gross 4628.00 - 5000.00 = -372.00
    ("12-11-2026", "BSX", "5000", "FOB", "FO", "BSX", "European Call", "82000",
     "19-11-2026", "2001", "14:10:00", "Buy", "20", "250"),
    ("12-11-2026", "BSX", "4628", "FOB", "FO", "BSX", "European Call", "82000",
     "19-11-2026", "2002", "14:55:30", "Sell", "20", "231.4"),
    # U4: a share, its date an Excel serial (46339 is 13-11-2026). Gross 15123.50 - 15000.00 = 123.50
    (Num("46339"), "RELIANCE INDUSTRIES LTD", "15000", "NSE", "EQ", "RELIANCE", "", "",
     "", "3001", "09:45:00", "Buy", "10", "1500"),
    (Num("46339"), "RELIANCE INDUSTRIES LTD", "15123.5", "NSE", "EQ", "RELIANCE", "", "",
     "", "3002", "15:05:00", "Sell", "10", "1512.35"),
    # U5: a NIFTY call bought and still open
    ("13-11-2026", "NIFTY", "5200", "FON", "FO", "NIFTY", "European Call", "24200",
     "01-12-2026", "3003", "10:00:00", "Buy", "65", "80"),
    # Refused: a futures row (no real one has been seen, so its form is not guessed)
    ("13-11-2026", "NIFTY", "1560000", "FON", "FO", "NIFTY", "Future", "",
     "01-12-2026", "3004", "10:30:00", "Buy", "65", "24000"),
    # Refused: an amount that is not quantity x price
    ("13-11-2026", "NIFTY", "999", "FON", "FO", "NIFTY", "European Call", "24000",
     "17-11-2026", "3005", "11:30:00", "Buy", "65", "100"),
    # Refused: an exchange this reader does not know
    ("13-11-2026", "GOLD", "5000", "MCX", "FO", "GOLD", "European Call", "120000",
     "01-12-2026", "3006", "12:00:00", "Buy", "1", "5000"),
]  # fmt: skip

FOOTER: list[list[str | Num]] = [[], ["This is a made-up note under the last row."]]

NUMERIC = {2, 7, 12, 13}  # Amount, Strike Price, Quantity, Price: number cells, as Excel keeps them


def rows(chosen: list[tuple] | None = None) -> list[list[str | Num]]:
    body: list[list[str | Num]] = []
    for r in chosen if chosen is not None else ROWS:
        body.append(
            [
                v if isinstance(v, Num) or i not in NUMERIC or v == "" else Num(v)
                for i, v in enumerate(r)
            ]
        )
    return [*PREAMBLE, HEADER, *body, *FOOTER]


def build(chosen: list[tuple] | None = None) -> bytes:
    """The workbook; `chosen` picks a subset of the rows, as a test needs."""
    return build_workbook(rows(chosen), sheet_name="TRADE")


if __name__ == "__main__":
    OUT.write_bytes(build())
    print(f"written: {OUT}")
