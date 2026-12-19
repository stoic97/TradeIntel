"""An upload no broker's map reads keeps its column names, and nothing else.

The next broker's map is drafted from the header of a file Scope could not read
(``cli draft-map``), so that header is kept: normalised (``read_map.normalise``), with a count
and the first and last time it was seen, and listed on the admin page. Nothing else of the file
is: no row, no file name (a file name can carry an account id), no account id, no trader id.

Which line is the header is decided from the top of the file only, and conservatively. A
header names columns, so a line is taken only when all of these hold:

- it has at least three cells, none of which holds a digit, an ``@`` or more than
  :data:`LONGEST` characters: a row of trades, a date, an account id, a client code or an
  address never qualifies;
- no cell reads as a person's name or a title: two or more words, none of them a word a
  column is named with (:data:`COLUMN_WORDS`), whatever their case;
- it heads a table: the next non-empty line has as many cells, and at least one of them reads
  as a number or a date. A preamble's label lines, a client's name split into cells and a
  report's title have no such line under them.

Of the lines that qualify, the widest is the header. A file with no such line keeps nothing.

A header stored before these rules is judged again when the app starts (:func:`prune`). It was
stored without case and without the line under it, so the name-or-title rule is the part of
the rule a stored header can still be held to; one that fails it is deleted.
"""

from __future__ import annotations

import csv
import hashlib
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.ctr.adapters.draft_map import SYNONYMS
from services.production.ctr.adapters.read_map import normalise
from services.production.ctr.intake import workbook
from services.production.db import models as m

FEWEST = 3
LONGEST = 40
"""A column's name is a few words; a longer cell is a sentence, a note or an address."""

COLUMN_WORDS: frozenset[str] = frozenset(
    {word for names in SYNONYMS.values() for name in names for word in name.split()}
    | {
        "amt",
        "avg",
        "balance",
        "brokerage",
        "charge",
        "charges",
        "client",
        "close",
        "code",
        "cost",
        "credit",
        "debit",
        "duty",
        "fee",
        "fees",
        "gross",
        "gst",
        "high",
        "id",
        "low",
        "loss",
        "lot",
        "lots",
        "ltp",
        "margin",
        "net",
        "no",
        "num",
        "open",
        "pnl",
        "profit",
        "realised",
        "realized",
        "remarks",
        "sebi",
        "settlement",
        "stamp",
        "status",
        "stt",
        "tax",
        "taxes",
        "total",
        "turnover",
        "units",
        "unrealised",
        "unrealized",
    }
)
"""The words columns are named with: every word of the draft map's synonyms, and the words
brokers' charge, profit and settlement columns use. A cell of two or more words holding none
of them is a name or a title, not a column."""

_NUMBER = re.compile(r"[-+(]?(?:₹|rs\.?)?\s*\d[\d,]*(?:\.\d+)?(?:e[-+]?\d+)?\)?%?", re.IGNORECASE)
_MONTH = r"[a-z]{3,9}\.?"
_DAY = (
    r"(?:\d{1,4}[-/.](?:\d{1,2}|" + _MONTH + r")[-/.]\d{2,4}"
    r"|\d{1,2}[ -]" + _MONTH + r"[ ,-]+\d{2,4}"
    r"|" + _MONTH + r" \d{1,2},? \d{2,4})"
)
_TIME = r"(?:[ t,]+\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:\s*[ap]m)?(?:\s*[a-z]{2,4})?)?"
_DATE = re.compile(_DAY + _TIME, re.IGNORECASE)
"""A day as brokers write one (02-11-2026, 2026-11-02, 02 Nov 2026, Nov 2, 2026), with or
without its time."""


def _cells(line: str) -> list[str]:
    try:
        return [c.strip().lstrip("﻿") for c in next(csv.reader([line]), [])]
    except csv.Error:
        return []


def _filled(cells: list[str]) -> list[str]:
    return [c for c in cells if c]


def looks_like_a_name(cell: str) -> bool:
    """Whether a cell reads as a person's name or a title rather than a column's name: two or
    more words, none of them a column word. Case is not needed: a stored header has none."""
    words = [w for w in normalise(cell).split() if w.isalpha() and len(w) > 1]
    return len(words) >= 2 and not any(w in COLUMN_WORDS for w in words)


def _names(cells: list[str]) -> tuple[str, ...] | None:
    filled = _filled(cells)
    if len(filled) < FEWEST:
        return None
    for cell in filled:
        if len(cell) > LONGEST or "@" in cell or any(ch.isdigit() for ch in cell):
            return None
        if looks_like_a_name(cell):
            return None
    names = tuple(n for n in (normalise(c) for c in filled) if n)
    return names if len(names) >= FEWEST else None


def _reads_as_a_value(cell: str) -> bool:
    return bool(_NUMBER.fullmatch(cell) or _DATE.fullmatch(cell))


def _width(cells: list[str]) -> int:
    """The cells up to the last filled one: a workbook stores a row without its empty tail."""
    filled = [i for i, c in enumerate(cells) if c]
    return filled[-1] + 1 if filled else 0


def _heads_a_table(cells: list[str], below: list[str]) -> bool:
    """Whether the next non-empty line has as many cells, one of them a number or a date."""
    for line in below:
        under = _cells(line)
        if not _filled(under):
            continue
        same = len(under) == len(cells) or _width(under) == _width(cells)
        return same and any(_reads_as_a_value(c) for c in under)
    return False


def header_of(text: str) -> tuple[str, ...] | None:
    """The file's header, normalised, or None where no line near the top is one."""
    lines = text.splitlines()
    best: tuple[str, ...] | None = None
    for at, line in enumerate(lines[: workbook.PREAMBLE_LIMIT]):
        cells = _cells(line)
        names = _names(cells)
        if names is None or (best is not None and len(names) <= len(best)):
            continue
        if _heads_a_table(cells, lines[at + 1 :]):
            best = names
    return best


def note(sess: Session, text: str, *, now: datetime | None = None) -> m.UnknownHeader | None:
    """Count this file's header among the unknown ones; None where it has no header to keep.
    The caller has already found that no adapter reads the file."""
    names = header_of(text)
    if names is None:
        return None
    columns = ",".join(names)
    key = hashlib.sha256(columns.encode("utf-8")).hexdigest()
    at = now or datetime.now(UTC)
    row = sess.scalars(select(m.UnknownHeader).where(m.UnknownHeader.key == key)).first()
    if row is None:
        row = m.UnknownHeader(key=key, columns=columns, seen_count=0, first_seen=at, last_seen=at)
        sess.add(row)
    row.seen_count += 1
    row.last_seen = at
    sess.flush()
    return row


def prune(sess: Session) -> int:
    """Delete every stored header holding a name that reads as a person's name or a title, and
    say how many went. The app runs it when it starts, so a header kept before the rule goes."""
    gone = 0
    for row in sess.scalars(select(m.UnknownHeader)).all():
        if any(looks_like_a_name(name) for name in row.columns.split(",")):
            sess.delete(row)
            gone += 1
    sess.flush()
    return gone


def listed(sess: Session) -> list[m.UnknownHeader]:
    """Every header kept, the most seen first, then the most recent."""
    rows = sess.scalars(select(m.UnknownHeader)).all()
    return sorted(rows, key=lambda r: (-r.seen_count, -r.last_seen.timestamp(), r.id))
