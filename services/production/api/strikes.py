"""Your strikes and expiries: every single option in its cell and its expiry row.

The cells are decided in one place, ``mirror.option_chain``. This module only lays them out for
the fact page and its card: each cell's link to its trades, and the counts the notes say. Counts
and facts only: no cell is called better or worse, and nothing says where to trade.
"""

from __future__ import annotations

from typing import Any

from services.production.api import scope_map as S
from services.production.mirror import metrics as mx
from services.production.mirror import option_chain as oc


def _row(cell: oc.Cell, filter_name: str) -> dict[str, Any]:
    return {
        "key": cell.key,
        "label": cell.label,
        "trades": cell.trades,
        "net": cell.net,
        "rate": cell.rate_percent,
        "href": S.see_all_href("strikes", **{filter_name: cell.key}) if cell.trades else None,
    }


def view(ctx: dict) -> dict:
    """The two tables and the notes' counts; empty tables when the marks weren't read."""
    got = oc.chain(ctx["trips"], ctx.get("option_marks") or {})
    return {
        "strike_rows": [_row(c, "chain") for row in got.grid for c in row],
        "left_rows": [_row(c, "tte") for c in got.left],
        "options": got.options,
        "placed": got.placed,
        "from_close": got.from_close,
        "minimum": mx.CLOCK_MINIMUM_TRADES,
    }


def options(ctx: dict) -> int:
    """How many single options the record holds: the card's and the wedge's figure."""
    return sum(1 for t in ctx["trips"] if oc.single_option(t) is not None)
