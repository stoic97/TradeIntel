"""A made-up pair of Dhan files, the trade-level file and Global Transactions, for the
joined-record tests (tests/unit/intake/test_joined_dhan_record.py and
tests/unit/api/test_joined_dhan_upload.py).

Four days: one in both files, one only in each, and a position bought in the trade-level file
and sold in Global. Every figure is made up and worked by hand. Values are kept small.
"""

from __future__ import annotations

import csv
import io

from services.production.ctr.adapters import dhan_global, dhan_tradebook
from services.production.ctr.intake import pipeline as pl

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


def global_file(rows: list[tuple[str, ...]]) -> str:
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
GLOBAL_TEXT = pl.text_of(global_file(GLOBAL_ROWS).encode())  # as an upload is read
