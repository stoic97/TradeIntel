"""A draft map from a file's column names alone, deterministically (``cli draft-map <id>``).

When an upload matches no broker's map, its header is kept (``intake.unknown_headers``). This
turns those names into a draft ``read:`` section: each field a map needs is given the column
whose name best matches it in the synonym table below, with a score. Nothing else is read: no
row, no model, no guess beyond the table. The same names always give the same draft.

The draft is ``verified: false`` and incomplete on purpose. A person completes it (the broker,
the side's words, the formats, the decoder), makes a made-up fixture in that shape with its
golden, and verifies it (``docs/runbooks/adding-a-broker.md``). The ``picks`` list holds one
column per field, with its score and the other columns it considered, so a page can show each
pick on its own.

Scores: a name that is one of the field's synonyms scores 1; a name holding a synonym as whole
words scores 0.6; a synonym holding the name scores 0.4. A column goes to the field it scores
highest for, the best pairs first, so no column is picked twice.
"""

from __future__ import annotations

from typing import Any

from services.production.ctr.adapters.read_map import normalise

SYNONYMS: dict[str, tuple[str, ...]] = {
    "timestamp": (
        "order execution time",
        "date and time",
        "date time",
        "trade date time",
        "execution date time",
        "timestamp",
        "trade timestamp",
        "order date time",
        "exchange time",
        "fill time",
    ),
    "date": ("trade date", "date", "order date", "transaction date", "execution date"),
    "time": ("trade time", "time", "order time", "execution time"),
    "side": (
        "buy sell",
        "trade type",
        "transaction type",
        "side",
        "buy or sell",
        "b s",
        "action",
        "type",
    ),
    "quantity": ("quantity", "qty", "traded qty", "filled qty", "trade quantity", "quantity lot"),
    "price": ("price", "trade price", "traded price", "avg price", "average price", "rate"),
    "value": ("amount", "total value", "trade value", "value", "net amount", "turnover"),
    "symbol": (
        "symbol",
        "trading symbol",
        "tradingsymbol",
        "symbol name",
        "scrip",
        "scrip name",
        "scrip contract",
        "contract",
        "instrument",
        "name",
    ),
    "exchange": ("exchange", "exch", "exchange segment"),
    "segment": ("segment", "series", "product segment"),
    "trade_id": ("trade id", "trade num", "trade no", "trade number"),
    "order_id": ("order id", "order no", "order number", "exchange order id"),
    "expiry": ("expiry", "expiry date"),
    "strike": ("strike", "strike price"),
    "option_type": ("option type", "instrument type", "call put", "opt type"),
    "product": ("product", "product type", "order type"),
    "isin": ("isin",),
}
"""Each field a map can name, with the column names brokers are known to give it."""

REQUIRED = ("timestamp", "side", "quantity", "price", "symbol")
"""What every map must find. A file with a date and a time column instead of one timestamp
fills ``timestamp`` from them (see ``draft``)."""

EXACT, WORDS, INSIDE = 1.0, 0.6, 0.4


def _words(text: str) -> tuple[str, ...]:
    return tuple(text.split())


def _holds(longer: tuple[str, ...], shorter: tuple[str, ...]) -> bool:
    n = len(shorter)
    return any(longer[i : i + n] == shorter for i in range(len(longer) - n + 1))


def score(field: str, column: str) -> float:
    """How well a column's name fits a field, by the synonym table: 1, 0.6, 0.4 or 0."""
    name = normalise(column)
    best = 0.0
    for synonym in SYNONYMS[field]:
        if name == synonym:
            return EXACT
        if _holds(_words(name), _words(synonym)):
            best = max(best, WORDS)
        elif _holds(_words(synonym), _words(name)):
            best = max(best, INSIDE)
    return best


def _pairs(columns: tuple[str, ...]) -> list[tuple[float, int, int, str, str]]:
    fields = list(SYNONYMS)
    out = []
    for fi, field in enumerate(fields):
        for ci, column in enumerate(columns):
            s = score(field, column)
            if s > 0:
                out.append((s, fi, ci, field, column))
    # Best score first; then the field's order above, then the column's order in the file.
    return sorted(out, key=lambda p: (-p[0], p[1], p[2]))


def picks(columns: tuple[str, ...]) -> list[dict[str, Any]]:
    """One pick per field the names give: the column, its score, and the others considered."""
    taken_fields: set[str] = set()
    taken_columns: set[str] = set()
    chosen: dict[str, dict[str, Any]] = {}
    pairs = _pairs(columns)
    for s, _, _, field, column in pairs:
        if field in taken_fields or column in taken_columns:
            continue
        taken_fields.add(field)
        taken_columns.add(column)
        chosen[field] = {"field": field, "column": column, "score": s}
    for pick in chosen.values():
        pick["also"] = [
            column
            for _, _, _, field, column in pairs
            if field == pick["field"] and column != pick["column"]
        ]
    return [chosen[f] for f in SYNONYMS if f in chosen]


def draft(columns: tuple[str, ...]) -> dict[str, Any]:
    """A draft map for a file with these columns: ``verified: false``, a ``read:`` section with
    every field the names gave, and the picks with their scores. Same names, same draft."""
    got = {p["field"]: p["column"] for p in picks(columns)}
    read: dict[str, Any] = {
        "broker_id": "",
        "file": ["csv", "xlsx"],
        "header": {"columns": list(columns)},
    }
    if "timestamp" in got:
        read["timestamp"] = {"column": got["timestamp"], "formats": [], "unreadable": ""}
    elif "date" in got and "time" in got:
        read["timestamp"] = {
            "date": {"column": got["date"], "formats": [], "unreadable": ""},
            "time": {"column": got["time"], "formats": [], "unreadable": ""},
        }
    if "side" in got:
        read["side"] = {"column": got["side"], "buy": [], "sell": [], "unknown": ""}
    if "quantity" in got:
        read["quantity"] = {"column": got["quantity"], "unit": "units"}
    if "price" in got:
        read["price"] = {"column": got["price"], "not_positive": ""}
        if "value" in got:
            read["price"]["value"] = got["value"]
    if "exchange" in got:
        read["exchange"] = {"columns": [got["exchange"]], "aliases": {}, "unknown": ""}
    if "product" in got:
        read["product"] = got["product"]
    read["instrument"] = {
        "decoder": "",
        "columns": {
            role: got[role]
            for role in ("symbol", "segment", "expiry", "strike", "option_type", "isin")
            if role in got
        },
    }
    if "trade_id" in got:
        read["trade_id"] = {"column": got["trade_id"], "identity": [got["trade_id"]]}
    read["fixture"] = ""
    read["golden"] = ""
    return {
        "broker": "",
        "adapter_id": "",
        "version": "1",
        "verified": False,
        "verified_on": None,
        "quantity_unit": "units",
        "exports": [],
        "missing": [
            f
            for f in REQUIRED
            if f not in got and not (f == "timestamp" and "date" in got and "time" in got)
        ],
        "picks": picks(columns),
        "read": read,
    }
