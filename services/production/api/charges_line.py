"""The calculated charges beside a result: what they came to, the result before them, and the
way to change the brokerage in them.

One place, so Home, the report's home, the import check and the charges step say the same
figures. None unless every charge on the import is ours, on a file with no charges column: a
record with charges its file states, a connected broker's trades and a record with none known
never carry this line. ``total_only`` is what the report's home says beside those instead.
"""

from __future__ import annotations

from decimal import Decimal

from services.production.api import charges_view, charges_words
from services.production.charges import brokerage, record
from services.production.ctr.intake import outcomes


def preset_of(imp) -> brokerage.Preset | None:
    """The published plan of the import's broker; None where we have none for it."""
    adapter = outcomes.adapter_for(imp.adapter_id)
    broker = adapter.file_map().broker.lower() if adapter else None
    return brokerage.presets().get(broker) if broker else None


def of(sess, imp, trips=None) -> dict | None:
    """Over ``trips``, the trades the headline counts, or the whole import where none are given.

    ``before`` is those trades' own result in the file, exact, so every page says one figure;
    beside a headline cut to whole rupees the three can differ by a rupee as read."""
    if imp is None or not record.ours_by_default(sess, imp):
        return None
    if trips is None or any(t.gross is None for t in trips):
        before, total = record.gross_of(sess, imp), record.calculated_total(sess, imp)
    else:
        before = sum((t.gross for t in trips), Decimal(0))
        total = before - sum((t.net for t in trips), Decimal(0))
    return {
        **_total(sess, imp, charges_view.between(before, before - total), trips),
        "before": before,
        "after": before - total,
        "brokerage_href": f"/imports/{imp.id}/charges" if preset_of(imp) else None,
    }


def total_only(sess, imp) -> dict | None:
    """The calculated total over the whole import and what it leaves out, with no figure before
    charges; None where no charge was calculated."""
    if imp is None or not record.calculated(sess, imp):
        return None
    return _total(sess, imp, record.calculated_total(sess, imp))


def _total(sess, imp, total: Decimal, trips=None) -> dict:
    return {
        "total": total,
        # Over the trades the headline counts: the charges page's one count (waterfall.no_charge).
        "not_priced": record.not_priced_reasons(sess, imp, trips),
        "exercise_left_out": record.exercise_left_out(sess, imp),
        "dhan": charges_words.counts_one_order_a_side(imp.adapter_id),
        "since": charges_words.table_start(),
    }
