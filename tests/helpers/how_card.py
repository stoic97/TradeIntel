"""The candle builder's view (``how_you_got_here.build``), as "/" built it for the old How card.

The card's template is retired (1321, comment 18938: the new Home's Account progress replaced
it). The builder stays, Account progress draws from it, and it still decides the figures the
card printed (the drop, the readout, the rows), so the tests that pinned those figures read
them on the view it returns: built from the record the loader gives (monkeypatched or real).
"""

from __future__ import annotations

from urllib.parse import parse_qs

from sqlalchemy import select

from services.production.api import how_you_got_here as H
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader


class NoCharges:
    """An import with no charges column and no export date."""

    fees_available = False
    export_date = None


def view(trips, imp=None, query: str = "", calculated: bool = False) -> dict:
    """The builder's view for these trades, with the book and timeframe a query would choose."""
    asked = parse_qs(query.lstrip("?"))
    return H.build(
        trips,
        imp or NoCharges(),
        asked.get("book", [None])[0],
        asked.get("tf", [None])[0],
        calculated=calculated,
    )


def of(engine, login_id: str, query: str = "") -> dict:
    """The builder's view for a signed-up trader's record, as the loader reads it."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        trips, imp = loader.load_for(sess, trader)
        calculated = charge_record.known(sess, imp)
    return view(trips, imp, query, calculated)
