"""An upload no broker's map reads keeps its column names, and nothing else.

The next broker's map is drafted from the header of a file Scope could not read
(``cli draft-map``), so that header is kept: normalised (``read_map.normalise``), with a count
and the first and last time it was seen, and listed on the admin page. Nothing else of the file
is: no row, no file name (a file name can carry an account id), no account id, no trader id.

Which line is the header is decided from the top of the file only, and conservatively. A
header names columns, so a line is taken only when it has at least three cells, none of which
holds a digit, an ``@`` or more than :data:`LONGEST` characters: a row of trades, a date, an
account id, a client code or an address never qualifies. Of the lines that do, the widest is
the header (a preamble's label lines are narrower than the table under them). A file with no
such line keeps nothing.
"""

from __future__ import annotations

import csv
import hashlib
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.ctr.adapters.read_map import normalise
from services.production.ctr.intake import workbook
from services.production.db import models as m

FEWEST = 3
LONGEST = 40
"""A column's name is a few words; a longer cell is a sentence, a note or an address."""


def _cells(line: str) -> list[str]:
    try:
        return [c.strip().lstrip("﻿") for c in next(csv.reader([line]), [])]
    except csv.Error:
        return []


def _names(cells: list[str]) -> tuple[str, ...] | None:
    filled = [c for c in cells if c]
    if len(filled) < FEWEST:
        return None
    for cell in filled:
        if len(cell) > LONGEST or "@" in cell or any(ch.isdigit() for ch in cell):
            return None
    names = tuple(n for n in (normalise(c) for c in filled) if n)
    return names if len(names) >= FEWEST else None


def header_of(text: str) -> tuple[str, ...] | None:
    """The file's header, normalised, or None where no line near the top is one."""
    best: tuple[str, ...] | None = None
    for line in text.splitlines()[: workbook.PREAMBLE_LIMIT]:
        names = _names(_cells(line))
        if names is not None and (best is None or len(names) > len(best)):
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


def listed(sess: Session) -> list[m.UnknownHeader]:
    """Every header kept, the most seen first, then the most recent."""
    rows = sess.scalars(select(m.UnknownHeader)).all()
    return sorted(rows, key=lambda r: (-r.seen_count, -r.last_seen.timestamp(), r.id))
