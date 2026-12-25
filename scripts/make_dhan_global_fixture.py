"""Write the Dhan Global Transactions golden fixture: a made-up CSV laid out as Dhan's own.

Dhan Web, Statements & Reports -> Equity & F&O -> Global Transactions, CSV: a preamble (the
report's title and dates, then the account holder's name, client code, mobile and email),
a blank line, the header, one row per contract per trading day (quoted, the day written
with a midnight time), then a summary line and a note naming when it was downloaded. The
layout was read from a real download on 19 Dec 2026; every name, number and code below is
made up. Deterministic: the same bytes on every run.

    uv run python -m scripts.make_dhan_global_fixture
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

OUT = Path("data/fixtures/dhan_global_sample.csv")

HEADER = [
    "Date",
    "Scrip Name",
    "Exchange",
    "Bill No.",
    "Buy Qty.",
    "Buy Value",
    "Sell Qty.",
    "Sell Value",
    "Brokerage",
    "GST",
    "STT",
    "SEBI Fees",
    "Stamp Duty",
    "Txn. Charges",
    "Oth. Charges",
    "Gross Amount",
]

# (day, scrip, exchange, bill, buy qty, buy value, sell qty, sell value,
#  brokerage, gst, stt, sebi, stamp, txn, other, gross amount)
ROWS = [
    # D1: NIFTY 23000 CE (9 Apr), bought and sold on 6 Apr. Gross 7150.00 - 6500.00 = 650.00;
    # charges 40.00 + 7.20 + 7.15 + 0.01 + 0.20 + 2.44 + 0.00 = 57.00; gross amount 593.00.
    ("06 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23000 CE", "NSE", "900001", "65",
     "6500.00", "65", "7150.00", "40.00", "7.20", "7.15", "0.01", "0.20", "2.44", "0.00",
     "593.00"),
    # D2: BANKNIFTY 52000 PE (28 Apr) bought on 6 Apr and carried. Charges 20.00 + 3.60 +
    # 0.00 + 0.01 + 0.27 + 1.20 + 0.00 = 25.08.
    ("06 Apr 2026 00:00:00", "OPT BANKNIFTY 28 Apr 2026 52000 PE", "NSE", "900001", "30",
     "9000.00", "0", "0.00", "20.00", "3.60", "0.00", "0.01", "0.27", "1.20", "0.00",
     "-9025.08"),
    # D2 closed on 8 Apr: gross 7500.00 - 9000.00 = -1500.00. Charges 20.00 + 3.60 + 9.38 +
    # 0.01 + 0.00 + 1.00 + 0.00 = 33.99; the trip's charges 25.08 + 33.99 = 59.07.
    ("08 Apr 2026 00:00:00", "OPT BANKNIFTY 28 Apr 2026 52000 PE", "NSE", "900002", "0",
     "0.00", "30", "7500.00", "20.00", "3.60", "9.38", "0.01", "0.00", "1.00", "0.00",
     "7466.01"),
    # D3: MCX CRUDEOILM 6500 PE (16 Apr), 8 Apr. Gross 1400.00 - 1200.00 = 200.00; charges
    # 40.00 + 7.20 + 0.70 + 0.00 + 0.04 + 0.50 + 0.00 = 48.44.
    ("08 Apr 2026 00:00:00", "OPT CRUDEOILM 16 Apr 2026 6500 PE", "MCX", "900003", "10",
     "1200.00", "10", "1400.00", "40.00", "7.20", "0.70", "0.00", "0.04", "0.50", "0.00",
     "151.56"),
    # Refused: a scrip name in a form this reader doesn't know, on MCX, where no share trades
    ("08 Apr 2026 00:00:00", "MADE UP GOLD SPOT", "MCX", "900004", "5", "7000.00", "5",
     "7050.00", "20.00", "3.60", "1.76", "0.01", "0.11", "0.21", "0.00", "24.31"),
    # Refused: nothing bought and nothing sold
    ("08 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23100 CE", "NSE", "900005", "0", "0.00",
     "0", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00"),
]  # fmt: skip


def build(*, crlf: bool = False, rows: list[tuple[str, ...]] | None = None) -> bytes:
    """The fixture's bytes; ``rows`` in place of ``ROWS`` lays out other made-up rows the same
    way, for a test that needs a file of its own."""
    out = io.StringIO()
    end = "\r\n" if crlf else "\n"
    out.write(f"Global transction report,From 01-04-2026 to 30-04-2026{end}")
    out.write(f"Name,Made Up Trader{end}")
    out.write(f"UCC,ZZZZ00000Z{end}")
    out.write(f"Mobile,0000000000{end}")
    out.write(f"Email ID,made.up@example.com{end}")
    out.write(end)
    out.write(",".join(HEADER) + end)
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator=end)
    for row in ROWS if rows is None else rows:
        writer.writerow(row)
    out.write(end)
    out.write(f"Net P&L,1185.40,Brokerage,140.00,Gross P&L,-650.00,Total Charges,213.83{end}")
    out.write(end)
    out.write(f"NOTE : This sheet was downloaded at 30/04/2026 18:00{end}")
    return out.getvalue().encode("utf-8")


def main() -> None:
    OUT.write_bytes(build())
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
