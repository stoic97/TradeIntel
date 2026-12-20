"""An uploaded file, as the text the pipeline reads (TICKET-895).

Dhan exports CSV. Groww exports an Excel workbook with a preamble above its header: the
account holder's name, his client code, and a line naming the date range. The pipeline
reads text that starts at a header, so this turns either kind of file into that:

* a workbook's first sheet becomes CSV lines, each cell's stored text kept as written,
  so a value is never round-tripped through a float;
* anything above a known adapter's header is dropped, so the name and client code are
  never read into a row, kept in a row's raw text, or shown back. Which rows are a header
  the caller says (``outcomes.is_header``): an exact header, or one holding every column a
  broker's map requires.

The raw file itself is stored as uploaded, encrypted (ADR-007), like every upload. A
file with no known header comes back whole, and the format check rejects it as before.
Standard library only: a workbook is a zip of XML, and that is all this needs to read.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_ZIP_MAGIC = b"PK\x03\x04"
PREAMBLE_LIMIT = 40
"""How far down a header may sit. Groww's is on row 6, Upstox's on row 11 and Angel One's on
row 34, under its charges summary; a header further than this is not a preamble, it is a
different file."""


class UnreadableWorkbook(ValueError):
    """A file that says it is a workbook and cannot be read as one."""


def is_workbook(content: bytes) -> bool:
    return content[:4] == _ZIP_MAGIC


def _column(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref)
    n = 0
    for ch in letters[0] if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _number(text: str) -> str:
    """A numeric cell's text, with a float's last-place noise taken off.

    Excel stores 1234.5 as "1234.5", but a writer that went through a float can store
    1234.4999999999998. Six places is finer than any price or value a broker reports.
    """
    try:
        value = Decimal(text)
    except InvalidOperation:
        return text
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -6:
        value = value.quantize(Decimal("0.000001")).normalize()
        return format(value, "f")
    return text


def workbook_rows(content: bytes) -> list[list[str]]:
    """The first sheet's rows, each cell as text, empty cells as ''."""
    try:
        book = zipfile.ZipFile(io.BytesIO(content))
        names = set(book.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for item in ET.fromstring(book.read("xl/sharedStrings.xml")).findall(f"{_MAIN}si"):
                shared.append("".join(t.text or "" for t in item.iter(f"{_MAIN}t")))
        workbook = ET.fromstring(book.read("xl/workbook.xml"))
        first = workbook.find(f"{_MAIN}sheets/{_MAIN}sheet")
        rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        # A missing sheet or target raises AttributeError, caught below as an unreadable workbook.
        target = next(r.get("Target") for r in rels if r.get("Id") == first.get(f"{_REL}id"))  # type: ignore[union-attr]  # None raises AttributeError, caught below
        sheet = ET.fromstring(book.read("xl/" + target.lstrip("/").removeprefix("xl/")))  # type: ignore[union-attr]  # None raises AttributeError, caught below
    except (zipfile.BadZipFile, KeyError, StopIteration, AttributeError, ET.ParseError) as exc:
        raise UnreadableWorkbook(f"not a readable workbook: {exc}") from exc

    rows: list[list[str]] = []
    for row in sheet.iter(f"{_MAIN}row"):
        cells: dict[int, str] = {}
        for cell in row.findall(f"{_MAIN}c"):
            kind = cell.get("t")
            value = cell.find(f"{_MAIN}v")
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in cell.iter(f"{_MAIN}t"))
            elif value is None or value.text is None:
                continue
            elif kind == "s":
                text = shared[int(value.text)]
            elif kind in ("str", "b", "e"):
                text = value.text
            else:
                text = _number(value.text)
            cells[_column(cell.get("r", "A"))] = text
        width = max(cells, default=-1) + 1
        rows.append([cells.get(i, "") for i in range(width)])
    return rows


IsHeader = Callable[[tuple[str, ...]], bool]
"""Whether a row's cells, stripped and without trailing empties, are a header we know."""


def _from_header(rows: list[list[str]], is_header: IsHeader) -> list[list[str]]:
    """The rows from the first known header down, or all of them if there is none."""
    for at, row in enumerate(rows[:PREAMBLE_LIMIT]):
        cells = [c.strip().lstrip("\ufeff") for c in row]
        while cells and not cells[-1]:
            cells.pop()
        # A sheet may leave its first columns empty (Zerodha's does): the table starts
        # where its header does, on every row below it too. A row whose last cells are
        # empty is stored without them, so it is given back the header's width.
        lead = next((i for i, c in enumerate(cells) if c), 0)
        header = cells[lead:]
        if is_header(tuple(header)):
            width = len(header)
            body = [r[lead:] + [""] * (width - len(r[lead:])) for r in rows[at + 1 :]]
            return [header, *body]
    return rows


def _csv_from_header(text: str, is_header: IsHeader) -> str:
    """A CSV from its header line down, read only near the top; the rest is never parsed.

    A file whose header is its first line comes back byte for byte. Only the first
    :data:`PREAMBLE_LIMIT` lines are looked at, each on its own, so a broken or enormous
    line further down can't stop the format check from rejecting the file in its words.
    """
    lines = text.splitlines(keepends=True)
    for at, line in enumerate(lines[:PREAMBLE_LIMIT]):
        try:
            cells = next(csv.reader([line.rstrip("\r\n")]), [])
        except csv.Error:
            continue
        cells = [c.strip().lstrip("\ufeff") for c in cells]
        while cells and not cells[-1]:
            cells.pop()
        if is_header(tuple(cells)):
            return text if at == 0 else "".join(lines[at:])
    return text


def text_of(content: bytes, is_header: IsHeader) -> str:
    """The upload as the pipeline reads it: CSV text beginning at its header."""
    if not is_workbook(content):
        return _csv_from_header(content.decode("utf-8-sig", errors="replace"), is_header)
    rows = _from_header(workbook_rows(content), is_header)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in rows:
        if any(cell.strip() for cell in row):
            writer.writerow(row)
    return out.getvalue()
