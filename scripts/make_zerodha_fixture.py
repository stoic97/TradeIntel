"""Write the Zerodha golden fixture, a made-up Console tradebook, as CSV and as XLSX.

Console (Reports, then Tradebook) gives one segment per download and at most 365 days per
download, as CSV or XLSX. The CSV is the header and then one row per trade (an exchange
fill, with its own trade id; one order can fill as several trades). The XLSX carries the
same columns under a few lines naming the account and the period, with an empty first
column. Every name, code, id and figure here is made up.

The layout is the public one (founder ruling, gate 2): Zerodha's own pages, checked
against public open-source readers of the file. An equity download has 13 columns; a
derivatives download adds ``expiry_date``, and F&O rows name the NFO exchange.

``ROWS`` holds every segment in one list, so the golden reads them as one file;
``build_csv(rows)`` and ``build_xlsx(rows)`` write any subset, which is how a test makes
the separate per-segment, per-year downloads a trader would drop together.

    uv run python scripts/make_zerodha_fixture.py
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

CSV_OUT = Path("data/fixtures/zerodha_tradebook_sample.csv")
XLSX_OUT = Path("data/fixtures/zerodha_tradebook_sample.xlsx")

HEADER = [
    "symbol",
    "isin",
    "trade_date",
    "exchange",
    "segment",
    "series",
    "trade_type",
    "auction",
    "quantity",
    "price",
    "trade_id",
    "order_id",
    "order_execution_time",
    "expiry_date",
]

# (symbol, isin, trade_date, exchange, segment, series, trade_type, auction, quantity,
#  price, trade_id, order_id, order_execution_time, expiry_date) -- oldest first.
ROWS: list[tuple[str, ...]] = [
    # 2025, F&O: a NIFTY monthly future, 75 to the lot then
    ("NIFTY25NOVFUT", "", "2025-11-10", "NFO", "FO", "", "buy", "false", "75", "25900.00",
     "40000001", "1100000000000001", "2025-11-10T09:20:14", "2025-11-25"),
    ("NIFTY25NOVFUT", "", "2025-11-12", "NFO", "FO", "", "sell", "false", "75", "25980.50",
     "40000002", "1100000000000002", "2025-11-12T15:10:02", "2025-11-25"),
    # 2025, equity: a share bought and sold the same day
    ("RELIANCE", "INE002A01018", "2025-11-03", "NSE", "EQ", "EQ", "buy", "false", "10",
     "2500.00", "50000001", "1200000000000001", "2025-11-03T09:31:12", ""),
    ("RELIANCE", "INE002A01018", "2025-11-03", "NSE", "EQ", "EQ", "sell", "false", "10",
     "2521.05", "50000002", "1200000000000002", "2025-11-03T14:45:03", ""),
    # 2026, equity: one order filled as two trades at two prices
    ("INFY", "INE009A01021", "2026-11-02", "NSE", "EQ", "EQ", "buy", "false", "2", "1530.10",
     "50000003", "1200000000000003", "2026-11-02T10:05:40", ""),
    ("INFY", "INE009A01021", "2026-11-02", "NSE", "EQ", "EQ", "buy", "false", "1", "1530.25",
     "50000004", "1200000000000003", "2026-11-02T10:05:41", ""),
    ("INFY", "INE009A01021", "2026-11-04", "NSE", "EQ", "EQ", "sell", "false", "3", "1600.00",
     "50000005", "1200000000000004", "2026-11-04T11:20:09", ""),
    # 2026, equity: a share on BSE, held overnight
    ("TATASTEEL", "INE081A01020", "2026-11-05", "BSE", "EQ", "A", "buy", "false", "20",
     "155.00", "60000001", "1300000000000001", "2026-11-05T10:40:00", ""),
    ("TATASTEEL", "INE081A01020", "2026-11-06", "BSE", "EQ", "A", "sell", "false", "20",
     "153.10", "60000002", "1300000000000002", "2026-11-06T12:15:30", ""),
    # 2026, equity: a partial close, 6 of 10 left open
    ("ITC", "INE154A01025", "2026-11-09", "NSE", "EQ", "EQ", "buy", "false", "10", "410.00",
     "50000006", "1200000000000005", "2026-11-09T09:45:00", ""),
    ("ITC", "INE154A01025", "2026-11-10", "NSE", "EQ", "EQ", "sell", "false", "4", "413.00",
     "50000007", "1200000000000006", "2026-11-10T10:30:00", ""),
    # 2026, F&O: a monthly option, the symbol has no day and expiry_date gives it
    ("BANKNIFTY26NOV52000PE", "", "2026-11-10", "NFO", "FO", "", "buy", "false", "30",
     "170.00", "40000003", "1100000000000003", "2026-11-10T11:00:00", "2026-11-24"),
    ("BANKNIFTY26NOV52000PE", "", "2026-11-11", "NFO", "FO", "", "sell", "false", "30",
     "155.00", "40000004", "1100000000000004", "2026-11-11T14:00:00", "2026-11-24"),
    # 2026, F&O: a weekly option, one NIFTY lot of 65 in units
    ("NIFTY26N1724000CE", "", "2026-11-12", "NFO", "FO", "", "buy", "false", "65", "102.00",
     "40000005", "1100000000000005", "2026-11-12T10:00:00", "2026-11-17"),
    ("NIFTY26N1724000CE", "", "2026-11-13", "NFO", "FO", "", "sell", "false", "65", "109.60",
     "40000006", "1100000000000006", "2026-11-13T10:00:00", "2026-11-17"),
    # 2026, commodity: MCX futures, whose expiry only expiry_date can give
    ("CRUDEOIL26DECFUT", "", "2026-11-16", "MCX", "COM", "", "buy", "false", "100", "5800.00",
     "70000001", "1400000000000001", "2026-11-16T19:05:00", "2026-12-17"),
    ("CRUDEOIL26DECFUT", "", "2026-11-17", "MCX", "COM", "", "sell", "false", "100",
     "5835.00", "70000002", "1400000000000002", "2026-11-17T21:40:00", "2026-12-17"),
    ("GOLDM26DECFUT", "", "2026-11-18", "MCX", "COM", "", "buy", "false", "10", "76000.00",
     "70000003", "1400000000000003", "2026-11-18T10:15:00", "2026-12-04"),
    ("GOLDM26DECFUT", "", "2026-11-18", "MCX", "COM", "", "sell", "false", "10", "75850.00",
     "70000004", "1400000000000004", "2026-11-18T16:30:00", "2026-12-04"),
    # 2026, currency: a USDINR future, 1000 dollars to the lot, in units
    ("USDINR26NOVFUT", "", "2026-11-19", "CDS", "CDS", "", "buy", "false", "1000", "84.1025",
     "80000001", "1500000000000001", "2026-11-19T09:30:00", "2026-11-26"),
    ("USDINR26NOVFUT", "", "2026-11-19", "CDS", "CDS", "", "sell", "false", "1000",
     "84.1500", "80000002", "1500000000000002", "2026-11-19T15:20:00", "2026-11-26"),
    # rows nothing can read: no instrument, no time, and a side that is not buy or sell
    ("NOT A CONTRACT", "", "2026-11-20", "NFO", "FO", "", "buy", "false", "1", "100.00",
     "40000007", "1100000000000007", "2026-11-20T11:10:00", ""),
    ("SBIN", "INE062A01020", "2026-11-20", "NSE", "EQ", "EQ", "buy", "false", "5", "800.00",
     "50000008", "1200000000000007", "", ""),
    ("SBIN", "INE062A01020", "2026-11-20", "NSE", "EQ", "EQ", "short", "false", "5", "800.00",
     "50000009", "1200000000000008", "2026-11-20T11:15:00", ""),
]  # fmt: skip


def _shaped(rows: list[tuple[str, ...]] | None) -> tuple[list[str], list[tuple[str, ...]]]:
    """An equity download has no expiry_date column; any other carries it."""
    rows = ROWS if rows is None else rows
    if rows and all(r[HEADER.index("segment")] == "EQ" for r in rows):
        return HEADER[:-1], [r[:-1] for r in rows]
    return HEADER, rows


def build_csv(rows: list[tuple[str, ...]] | None = None) -> bytes:
    """Console's CSV: the header, then the rows, LF line ends, no quoting needed."""
    header, body = _shaped(rows)
    lines = [",".join(header), *(",".join(r) for r in body)]
    return ("\n".join(lines) + "\n").encode("utf-8")


_PREAMBLE_ROWS = 14
"""The workbook's header sits on row 15 under an account line and a title line, and
column A is empty. No source documents the XLSX's preamble; it is made up here to show
the reader finds the header under any preamble of up to 20 rows, in any column."""


def _col(i: int) -> str:
    return "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[i]


def _sheet_and_strings(rows: list[tuple[str, ...]], title: str) -> tuple[str, str]:
    strings: list[str] = []

    def s(text: str) -> int:
        if text not in strings:
            strings.append(text)
        return strings.index(text)

    grid: list[list[str]] = [[] for _ in range(_PREAMBLE_ROWS)]
    grid[1] = ["", "Client ID", "XX0000"]
    grid[3] = ["", title]
    header, body = _shaped(rows)
    grid += [["", *header], *(["", *r] for r in body)]
    numeric = {HEADER.index("quantity") + 1, HEADER.index("price") + 1}

    out = []
    for r, row in enumerate(grid, start=1):
        cells = []
        for c, v in enumerate(row):
            if v == "":
                continue
            ref = f"{_col(c)}{r}"
            if c in numeric and r > _PREAMBLE_ROWS + 1:
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="s"><v>{s(v)}</v></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(out)}</sheetData></worksheet>"
    )
    shared = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'count="{len(strings)}" uniqueCount="{len(strings)}">'
        + "".join(f"<si><t>{escape(t)}</t></si>" for t in strings)
        + "</sst>"
    )
    return sheet, shared


_PARTS = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        "</Types>"
    ),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    ),
    "xl/workbook.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Tradebook" sheetId="1" r:id="rId1"/></sheets></workbook>'
    ),
    "xl/_rels/workbook.xml.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        "</Relationships>"
    ),
}


def build_xlsx(
    rows: list[tuple[str, ...]] | None = None, title: str = "Tradebook for all segments"
) -> bytes:
    """Console's XLSX: the same rows under a preamble, deterministic to the byte."""
    sheet, shared = _sheet_and_strings(ROWS if rows is None else rows, title)
    parts = {**_PARTS, "xl/worksheets/sheet1.xml": sheet, "xl/sharedStrings.xml": shared}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as book:
        for name, body in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 18, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # "made on Unix", whatever OS runs this: same bytes everywhere
            book.writestr(info, body)
    return buffer.getvalue()


def segment_rows(segment: str, year: str) -> list[tuple[str, ...]]:
    """One download's rows: one Console segment, one year, as a trader would fetch them."""
    return [r for r in ROWS if r[4] == segment and r[2].startswith(year)]


if __name__ == "__main__":
    CSV_OUT.write_bytes(build_csv())
    XLSX_OUT.write_bytes(build_xlsx())
    print(f"written: {CSV_OUT}, {XLSX_OUT}")
