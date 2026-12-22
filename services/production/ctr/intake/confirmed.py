"""A file from a broker Scope has no checked reader for, read from the columns the trader confirms.

The founder's ruling on the broker-connect epic (18 Dec 2026): checked readers first, one per
broker, built to the Zerodha reader's bar; for any other broker, Scope finds the symbol, buy or
sell, quantity, price and date (and time) columns, shows its pick for each, and the trader
confirms or changes each one by tapping a column header. Nothing is typed, and nothing is read
until every column is confirmed.

What this module holds, and what it does not:

* **The picks** come from the column names alone, by the draft-map synonym table
  (``adapters.draft_map``): the same names always give the same picks, and no row is read to
  make them.
* **The reader** is the one generic reader (``adapters.columns``). The confirmed columns become a
  ``read:`` section like any broker's map, checked by the same schema (``read_map``); the symbol
  is read by the ``trading_symbol`` decoder. There is no second reader.
* **What a confirmed reader never does:** guess charges (``pipeline.plan_import`` prices nothing
  it reads), read a column the trader did not confirm, or take a column by a typed name. The
  words it takes for buy and sell, and the date and time layouts, are fixed here; a row in any
  other is refused with its reason, never guessed at.
* **A checked reader replaces it.** A file a verified map's reader takes is read by that reader
  (``pipeline.reader_of``), and a reading made from confirmed columns is out of date as soon as
  a checked reader takes the file it read (``pipeline.out_of_date``): one that lands for the
  broker but reads another of its exports leaves the reading as it is, and offers nothing.
* **No charges are added to it.** Not worked out, and not taken from a charges file either,
  until a checked reader reads it (``charges.record.build``, ``routes_charges``).

The record says how it was read: every page drawn from it carries :data:`LINE`.
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.ctr.adapters import columns as generic
from services.production.ctr.adapters import draft_map, filemap, symbols
from services.production.ctr.adapters import read_map as rmap
from services.production.ctr.adapters.table import RowRejected
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import unknown_headers, workbook
from services.production.db import models as m

CONFIRMED = "confirmed_columns_v1"
"""The adapter id's stem; a reading's own id adds the broker's key and the map's row id."""

COLUMNS = ("symbol", "side", "quantity", "price", "date", "time", "exchange")
"""The columns he confirms by a tap on a header, in the order the page asks for them."""

UNIT = "unit"
"""Whether the quantity counts lots or units: two taps, no column, asked last."""

INDIA = ZoneInfo("Asia/Kolkata")

ROLES = (*COLUMNS, UNIT)
"""Everything he confirms before anything is read, in the order the page asks."""

LABELS = {
    "symbol": "symbol",
    "side": "buy or sell",
    "quantity": "quantity",
    "price": "price",
    "date": "date",
    "time": "time",
    "exchange": "exchange",
    UNIT: "quantity in",
}

IN_DATE = "in_date"
"""The time's answer where the date column carries the time too."""

NO_EXCHANGE = "none"
"""The exchange's answer where the file has no exchange column."""

LOTS = "lots"
UNITS = "units"
"""The quantity's two answers. Founder's ruling, 19 Dec 2026: a wrong unit changes every rupee
figure silently, so he says which; with lots, each quantity is multiplied by its contract's lot
size from the profiles, and a contract with no known lot size is refused, never guessed."""

EXCHANGES = {
    "NSE": "NSE",
    "BSE": "BSE",
    "NFO": "NSE",
    "BFO": "BSE",
    "MCX": "MCX",
    "NSE_EQ": "NSE",
    "BSE_EQ": "BSE",
    "NSE_FNO": "NSE",
    "BSE_FNO": "BSE",
    "MCX_COMM": "MCX",
}
"""The words an exchange column is written in. A share on BSE is read on BSE; a future's or an
option's exchange is its symbol's."""

LINE = "Read from the columns you confirmed, not a checked {broker} reader."
"""Founder's ruling on the epic, 18 Dec 2026: the record and every page built from it."""

BUY = ("BUY", "B", "BOUGHT", "PURCHASE")
SELL = ("SELL", "S", "SOLD", "SALE")
"""The words a buy or a sell is written in. Upper case; a cell is compared in upper case."""

MOMENTS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%b-%Y %H:%M:%S",
    "%d-%b-%Y %H:%M",
    "%d %b %Y %H:%M:%S",
    "%d %b %Y %H:%M",
)
DAYS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y")
CLOCKS = ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p")
"""Date and time layouts, the day always before the month: an Indian broker's file writes it so,
and a month-first date is refused rather than read as another day."""


# ---------- the file's header ----------


def _qualifies(cells: list[str]) -> bool:
    """A line that can be a header, by the rule ``unknown_headers`` keeps one by: three names
    or more, none holding a digit, an ``@`` or more characters than a column's name has."""
    filled = [c for c in cells if c]
    if len(filled) < unknown_headers.FEWEST:
        return False
    return all(
        len(c) <= unknown_headers.LONGEST and "@" not in c and not any(ch.isdigit() for ch in c)
        for c in filled
    )


def _trimmed(row: list[str]) -> list[str]:
    cells = [c.strip().lstrip("﻿") for c in row]
    while cells and not cells[-1]:
        cells.pop()
    lead = next((i for i, c in enumerate(cells) if c), 0)
    return cells[lead:]


def _top_rows(content: bytes) -> list[list[str]]:
    if workbook.is_workbook(content):
        try:
            return workbook.workbook_rows(content)[: workbook.PREAMBLE_LIMIT]
        except workbook.UnreadableWorkbook:
            return []
    lines = content.decode("utf-8-sig", errors="replace").splitlines()[: workbook.PREAMBLE_LIMIT]
    rows = []
    for line in lines:
        try:
            rows.append(next(csv.reader([line]), []))
        except csv.Error:
            rows.append([])
    return rows


def header_of(content: bytes) -> tuple[str, ...] | None:
    """The file's column names as written, or None where no line near the top is a header.
    Of the lines that can be one, the widest: a preamble's label lines are narrower."""
    best: list[str] | None = None
    for row in _top_rows(content):
        cells = _trimmed(row)
        if _qualifies(cells) and (best is None or len(cells) > len(best)):
            best = cells
    return tuple(best) if best else None


def key_of(header: tuple[str, ...]) -> str:
    """A layout's key: its column names, normalised, in order."""
    names = ",".join(rmap.normalise(c) for c in header)
    return hashlib.sha256(names.encode("utf-8")).hexdigest()


def tappable(header: tuple[str, ...]) -> list[bool]:
    """Whether each column can be tapped: it has a name, and no other column has the same one
    once normalised (a reader matches columns by name, so two of a name can't be told apart)."""
    names = [rmap.normalise(c) for c in header]
    return [bool(n) and names.count(n) == 1 for n in names]


# ---------- Scope's picks ----------


def proposals(header: tuple[str, ...]) -> dict[str, str | None]:
    """Scope's pick for each field, by the synonym table; None where no name fits. A column
    that holds the date and the time gives both, the time as :data:`IN_DATE`."""
    ok = dict(zip(header, tappable(header), strict=True))
    got = {p["field"]: p["column"] for p in draft_map.picks(header) if ok.get(p["column"], False)}
    # The exchange only by an exact name: a column holding the word (an exchange order id)
    # is no exchange, and a file with none says so with one tap.
    exact = {
        p["column"]
        for p in draft_map.picks(header)
        if p["field"] == "exchange" and p["score"] == 1 and ok.get(p["column"], False)
    }
    out: dict[str, str | None] = {
        "symbol": got.get("symbol"),
        "side": got.get("side"),
        "quantity": got.get("quantity"),
        "price": got.get("price"),
        "date": None,
        "time": None,
        "exchange": next(iter(exact), NO_EXCHANGE),
        UNIT: None,
    }
    if "timestamp" in got:
        out["date"], out["time"] = got["timestamp"], IN_DATE
    elif "date" in got:
        out["date"], out["time"] = got["date"], got.get("time")
    return out


def complete(columns: dict[str, str]) -> bool:
    """Whether every field is confirmed, the quantity's unit among them."""
    return all(columns.get(role) for role in ROLES) and columns[UNIT] in (LOTS, UNITS)


def unit_pick(columns: dict[str, str], contents: list[bytes]) -> str | None:
    """Scope's pick for the quantity's unit, where it can tell; None where it can't.

    Units, where every row read is a whole number of its contract's known lot size and some
    contract's lot is more than one (a file counting lots would hold 1, 2, 3 there). Nothing
    else is a pick: a row whose lot size is unknown, a quantity that is not whole lots, or a
    file of shares only (a share's lot is one share, so the two read alike) leaves the choice
    to him. Read only once every column is confirmed; nothing read here is kept."""
    if not all(columns.get(role) for role in COLUMNS):
        return None
    rm = read_map_of({**columns, UNIT: UNITS}, broker_id="pick", adapter_id=f"{CONFIRMED}:pick:0")
    some_lot = False
    for content in contents:
        text = workbook.text_of(content, lambda cells: rmap.matches(rm, cells))
        try:
            # A stand-in trader and file hash: these fills are looked at here and never kept.
            parsed = generic.parse(rm, text.splitlines(), trader_id="0", raw_hash="0" * 64)
        except ValueError:
            return None
        for fill in parsed.fills:
            contract = symbols.Contract(
                fill.exchange, fill.segment, fill.symbol, fill.expiry, fill.strike, fill.option_type
            )
            try:
                size = generic.lot_size(contract, fill.ts.astimezone(INDIA).date())
            except RowRejected:
                return None
            if fill.quantity % size:
                return None
            some_lot = some_lot or size > 1
    return UNITS if some_lot else None


# ---------- the reader ----------


def read_map_of(columns: dict[str, str], *, broker_id: str, adapter_id: str) -> rmap.ReadMap:
    """The confirmed columns as a ``read:`` section, checked by the schema every map is. The
    time is read as India's clock (the map's zone, ``Asia/Kolkata``), as the page says."""
    sentinels = (IN_DATE, NO_EXCHANGE)
    used = list(dict.fromkeys(columns[r] for r in COLUMNS if columns[r] not in sentinels))
    exchange = columns["exchange"] if columns["exchange"] != NO_EXCHANGE else None
    if columns["time"] == IN_DATE:
        timestamp: dict[str, Any] = {
            "column": columns["date"],
            "formats": list(MOMENTS),
            "excel_serial": True,
            "unreadable": "{cell!r} is not a date and a time of day",
        }
    else:
        timestamp = {
            "date": {
                "column": columns["date"],
                "formats": list(DAYS),
                "unreadable": "{raw!r} is not a date",
            },
            "time": {
                "column": columns["time"],
                "formats": list(CLOCKS),
                "unreadable": "{raw!r} is not a time of day",
            },
        }
    raw = {
        "broker_id": broker_id,
        "file": ["csv", "xlsx"],
        "header": {"columns": used, "strip": True},
        "order": [
            "side",
            *(["exchange"] if exchange else []),
            "timestamp",
            "instrument",
            "quantity",
            "price",
        ],
        "not_a_trade": [{"fewer_filled_cells_than": 3}],
        "timestamp": timestamp,
        "side": {
            "column": columns["side"],
            "buy": list(BUY),
            "sell": list(SELL),
            "unknown": "{cell!r} is not a buy or a sell",
        },
        "quantity": {"column": columns["quantity"], "unit": columns[UNIT]},
        "price": {"column": columns["price"], "not_positive": "price {price} is not positive"},
        "instrument": {"decoder": "trading_symbol", "columns": {"symbol": columns["symbol"]}},
        "overlap": {"by": "trading_day", "with": columns["symbol"]},
        **(
            {
                "exchange": {
                    "columns": [exchange],
                    "aliases": EXCHANGES,
                    "unknown": "{cell!r} is not an exchange Scope reads",
                }
            }
            if exchange
            else {}
        ),
        "fixture": "",
        "golden": "",
    }
    return rmap.parse_section(raw, where="the columns you confirmed", adapter_id=adapter_id)


def adapter_id_of(row: m.ColumnMap) -> str:
    return f"{CONFIRMED}:{row.broker_key}:{row.id}"


def is_confirmed(adapter_id: str | None) -> bool:
    return bool(adapter_id) and str(adapter_id).startswith(f"{CONFIRMED}:")


def broker_key_from_adapter(adapter_id: str) -> str:
    """The broker's key a confirmed reading names (``kotak``, ``other``)."""
    return adapter_id.split(":")[1]


def reader(row: m.ColumnMap) -> oc.Adapter:
    """The adapter that reads his files from the columns he confirmed. Raises
    ``filemap.InvalidFileMap`` where they are not every field's."""
    columns = json.loads(row.columns)
    if not complete(columns):
        raise filemap.InvalidFileMap("the columns you confirmed: not every field is confirmed")
    adapter_id = adapter_id_of(row)
    rm = read_map_of(columns, broker_id=row.broker_key, adapter_id=adapter_id)
    own = filemap.FileMap(
        broker=row.broker_name,
        adapter_id=adapter_id,
        version="1",
        verified=False,
        verified_on=None,
        # Always units: a file in lots is multiplied out by the reader (``columns._quantity``).
        quantity_unit="units",
        exports=(filemap.Export("Your trade file", "your broker's reports", True),),
        read=rm,
    )
    return oc.read_by(rm, Path(oc.ADAPTER_DIR, "confirmed"), own_map=own, confirmed=True)


def _row_of(sess: Session, adapter_id: str, trader_id: int) -> m.ColumnMap | None:
    try:
        row_id = int(adapter_id.rsplit(":", 1)[1])
    except ValueError:
        return None
    row = sess.get(m.ColumnMap, row_id)
    return row if row is not None and row.trader_id == trader_id else None


def reader_of(sess: Session, imp: m.Import) -> oc.Adapter | None:
    """The reader a stored reading was made with: a checked broker reader by its id, or his
    confirmed columns. None where this code has neither."""
    if not is_confirmed(imp.adapter_id):
        return oc.adapter_for(imp.adapter_id)
    row = _row_of(sess, imp.adapter_id, imp.trader_id)
    if row is None:
        return None
    try:
        return reader(row)
    except filemap.InvalidFileMap:
        return None


def layout_of(sess: Session, imp: Any) -> tuple[str, ...] | None:
    """The column names his file was read under, where this reading was made from his
    confirmed columns; None for every other reading."""
    adapter_id = getattr(imp, "adapter_id", None)
    if not isinstance(adapter_id, str) or not is_confirmed(adapter_id):
        return None
    row = _row_of(sess, adapter_id, imp.trader_id)
    return tuple(json.loads(row.header)) if row is not None else None


def broker_name_of(sess: Session, imp: Any) -> str | None:
    """The broker a reading made from his confirmed columns names; None for every other."""
    adapter_id = getattr(imp, "adapter_id", None)
    if not isinstance(adapter_id, str) or not is_confirmed(adapter_id):
        return None
    row = _row_of(sess, adapter_id, imp.trader_id)
    return row.broker_name if row is not None else None


def broker_key_of(sess: Session, imp: Any) -> str | None:
    """The registry key of the broker a reading made from his confirmed columns was dropped
    under ("other" for a name he typed that is not on the list); None for every other."""
    adapter_id = getattr(imp, "adapter_id", None)
    if not isinstance(adapter_id, str) or not is_confirmed(adapter_id):
        return None
    row = _row_of(sess, adapter_id, imp.trader_id)
    return row.broker_key if row is not None else None


def line_for(sess: Session, imp: Any) -> str | None:
    """The line a page drawn from this reading carries, where it was read from confirmed
    columns; None for every other reading."""
    adapter_id = getattr(imp, "adapter_id", None)
    if not isinstance(adapter_id, str) or not is_confirmed(adapter_id):
        return None
    row = _row_of(sess, adapter_id, imp.trader_id)
    return LINE.format(broker=row.broker_name) if row is not None else None


# ---------- the row that waits on him ----------


def map_for(
    sess: Session, trader: m.Trader, header: tuple[str, ...], broker_key: str, broker_name: str
) -> m.ColumnMap:
    """His map for this broker and layout: the one he has, or a new one with nothing confirmed.
    A layout he has confirmed before keeps what he confirmed."""
    key = key_of(header)
    row = sess.scalars(
        select(m.ColumnMap).where(
            m.ColumnMap.trader_id == trader.id,
            m.ColumnMap.key == key,
            m.ColumnMap.broker_key == broker_key,
        )
    ).first()
    if row is None:
        row = m.ColumnMap(
            trader_id=trader.id,
            key=key,
            broker_key=broker_key,
            broker_name=broker_name,
            header=json.dumps(list(header)),
            columns="{}",
            created_at=datetime.now(UTC),
        )
        sess.add(row)
    row.broker_name = broker_name
    sess.flush()
    return row


def has_confirmed(sess: Session, trader_id: int) -> bool:
    """Whether he has ever had a file read from columns he confirmed."""
    found = sess.scalars(
        select(m.ColumnMap.id)
        .where(m.ColumnMap.trader_id == trader_id, m.ColumnMap.confirmed_at.is_not(None))
        .limit(1)
    ).first()
    return found is not None


def pending_files(row: m.ColumnMap) -> list[int]:
    return list(json.loads(row.pending)["files"]) if row.pending else []


def pending_with(sess: Session, trader: m.Trader, digest: str) -> m.ColumnMap | None:
    """The map an upload of these bytes is still waiting on, if one is."""
    for row in sess.scalars(
        select(m.ColumnMap).where(
            m.ColumnMap.trader_id == trader.id, m.ColumnMap.pending.is_not(None)
        )
    ):
        for raw_id in pending_files(row):
            raw = sess.get(m.RawFile, raw_id)
            if raw is not None and raw.sha256 == digest:
                return row
    return None
