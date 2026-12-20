"""Write the Fyers golden fixture, a made-up trade book CSV for one financial year (TICKET-1282).

Laid out as Fyers' Reports -> Trade Book download is publicly described: a preamble (the
report's title, its date range, the client fields left blank, when it was downloaded), a
blank line, the header, then one row per trade, newest first. The real file ends its lines CRLF; the committed one is LF, as every file added to the repository is, and ``build(crlf=True)`` writes CRLF for the test that reads it the same. The
header is the columns Fyers' own support page names; ``build(observed=True)`` writes the
header the open-source readers record for the real CSV instead, which Scope reads the same.
Every name, id and figure in it is made up. Deterministic: the same bytes on every run.

    uv run python -m scripts.make_fyers_fixture
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

OUT = Path("data/fixtures/fyers_tradebook_sample.csv")

HEADER = [
    "Name",
    "Date and time",
    "Side",
    "Product type",
    "Qty",
    "Traded price",
    "Total value",
    "Segment",
    "Exchange order ID",
    "FYERS order ID",
]
OBSERVED_HEADER = [
    "Symbol name",
    "Symbol code",
    "Date & time",
    "Side",
    "Product type",
    "Qty",
    "Traded price",
    "Total value",
    "Segment",
    "Exchange order ID",
    "OMS order ID",
]

# (name, when, side, product, qty, price, value, segment, exchange order id, fyers order id),
# newest first, as Fyers writes them.
THIS_YEAR = [
    # F3: a NIFTY monthly future, expiring on the month's last Tuesday, 29 Dec 2026.
    # Gross 65 x (24055.50 - 24010.00) = 2957.50
    ("NIFTY26DECFUT", "13 Nov 2026, 03:10:00 PM", "SELL", "Overnight", "65", "24055.5",
     "1,563,607.50", "Derivatives", "1.1E+15", "2.6E+13"),
    # Refused: a total value that is not quantity x price
    ("NIFTY26N1724000CE", "13 Nov 2026, 11:00:00 AM", "BUY", "Intraday", "65", "100",
     "9,999.00", "Derivatives", "1.1E+15", "2.6E+13"),
    # Refused: an MCX Silver Mini November option, a month whose options rule is not held
    ("SILVERM26NOV150000PE", "13 Nov 2026, 10:30:00 AM", "BUY", "Intraday", "5", "2000",
     "10,000.00", "Commodity", "1.6E+15", "2.6E+13"),
    # Refused: a share row (no real Fyers share row has been described, so not guessed)
    ("SBIN", "13 Nov 2026, 10:00:00 AM", "BUY", "Intraday", "10", "800",
     "8,000.00", "Capital Market", "1.1E+15", "2.6E+13"),
    ("NIFTY26DECFUT", "13 Nov 2026, 09:20:00 AM", "BUY", "Overnight", "65", "24010",
     "1,560,650.00", "Derivatives", "1.1E+15", "2.6E+13"),
    # F2: a SENSEX weekly call on BSE, 19 Nov 2026. Gross 40 x (236.75 - 210.00) = 1070.00
    ("SENSEX26N1982000CE", "12 Nov 2026, 02:50:30 PM", "SELL", "Intraday", "40", "236.75",
     "9,470.00", "Derivatives", "1.2E+15", "2.6E+13"),
    # C2: an MCX Gold Mini put, November 2026 (expires 27 Nov 2026 by MCX's rule).
    # Gross 10 x (1388.50 - 1520.00) = -1315.00
    ("GOLDM26NOV130000PE", "12 Nov 2026, 02:30:00 PM", "SELL", "Intraday", "10", "1388.5",
     "13,885.00", "Commodity", "1.7E+15", "2.6E+13"),
    ("SENSEX26N1982000CE", "12 Nov 2026, 02:05:00 PM", "BUY", "Intraday", "40", "210",
     "8,400.00", "Derivatives", "1.2E+15", "2.6E+13"),
    ("GOLDM26NOV130000PE", "12 Nov 2026, 11:00:00 AM", "BUY", "Intraday", "10", "1520",
     "15,200.00", "Commodity", "1.7E+15", "2.6E+13"),
    # C1: an MCX crude call, December 2026 (expires 16 Dec 2026 by MCX's rule), in the evening
    # session. Gross 100 x (104.50 - 90.00) = 1450.00
    ("CRUDEOIL26DEC7900CE", "11 Nov 2026, 09:15:00 PM", "SELL", "Intraday", "100", "104.5",
     "10,450.00", "Commodity", "1.8E+15", "2.6E+13"),
    ("CRUDEOIL26DEC7900CE", "11 Nov 2026, 07:00:00 PM", "BUY", "Intraday", "100", "90",
     "9,000.00", "Commodity", "1.8E+15", "2.6E+13"),
    # Fyers' offsetting entry: the opposite side, no time, product "-", an NDIR id. Not a trade.
    ("NIFTY26N1724000CE", "11 Nov 2026, 12:00:00 AM", "SELL", "-", "130", "105.5",
     "13,715.00", "Derivatives", "NDIR0000001", "NDIR0000001"),
    # F1: a NIFTY weekly call, 17 Nov 2026. Gross 130 x (99.20 - 105.50) = -819.00
    ("NIFTY26N1724000CE", "11 Nov 2026, 10:40:00 AM", "SELL", "Intraday", "130", "99.2",
     "12,896.00", "Derivatives", "1.3E+15", "2.6E+13"),
    ("NIFTY26N1724000CE", "11 Nov 2026, 09:25:10 AM", "BUY", "Intraday", "130", "105.5",
     "13,715.00", "Derivatives", "1.3E+15", "2.6E+13"),
    # F4: the April future bought in the year before (LAST_YEAR), sold on 1 Apr 2026. Alone,
    # this file holds only the sell; with last year's file it is one trip:
    # 65 x (23620.00 - 23500.00) = 7800.00
    ("NIFTY26APRFUT", "01 Apr 2026, 10:15:00 AM", "SELL", "Overnight", "65", "23620",
     "1,535,300.00", "Derivatives", "1.4E+15", "2.6E+13"),
]  # fmt: skip

LAST_YEAR = [
    ("NIFTY26APRFUT", "30 Mar 2026, 02:30:00 PM", "BUY", "Overnight", "65", "23500",
     "1,527,500.00", "Derivatives", "1.5E+15", "2.6E+13"),
]  # fmt: skip

FY = {"this": ("01/04/2026", "31/03/2027"), "last": ("01/04/2025", "31/03/2026")}


def _code(name: str) -> str:
    """Fyers' Symbol code column, in the observed header only: a readable form of the name."""
    return name.replace("26N17", " ").replace("26N19", " ")


def build(
    rows: list[tuple] | None = None,
    *,
    year: str = "this",
    observed: bool = False,
    crlf: bool = False,
) -> bytes:
    start, end = FY[year]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n" if crlf else "\n")
    writer.writerow(["Report Title", "Tradebook report"])
    writer.writerow(["Date Range", f"From {start} to {end}"])
    for label in ("Client Name", "Client ID", "PAN"):
        writer.writerow([label, ""])
    writer.writerow(["Download Timestamp", "01 Dec 2026 06:00:00 PM IST"])
    writer.writerow([])
    writer.writerow(OBSERVED_HEADER if observed else HEADER)
    chosen = rows if rows is not None else (THIS_YEAR if year == "this" else LAST_YEAR)
    for name, when, side, product, qty, price, value, segment, ex_id, fy_id in chosen:
        lead = [name, _code(name)] if observed else [name]
        writer.writerow([*lead, when, side, product, qty, price, value, segment, ex_id, fy_id])
    return out.getvalue().encode("utf-8")


if __name__ == "__main__":
    OUT.write_bytes(build())
    print(f"written: {OUT}")
