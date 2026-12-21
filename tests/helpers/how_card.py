"""The How you got here card, drawn as "/" drew it before Account progress replaced it on Home.

The card's module and template stay (the report's pages and these tests read them), so the
promises its tests pin are read on the card itself: built from the record the loader gives
(monkeypatched or real) and rendered through the app's own template environment.
"""

from __future__ import annotations

from urllib.parse import parse_qs

from sqlalchemy import select

from services.production.api import how_you_got_here as H
from services.production.api.app import TEMPLATES
from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader


class NoCharges:
    """An import with no charges column and no export date."""

    fees_available = False
    export_date = None


def render(trips, imp=None, query: str = "", calculated: bool = False) -> str:
    """The card for these trades, with the book and timeframe a query would choose."""
    asked = parse_qs(query.lstrip("?"))
    view = H.build(
        trips,
        imp or NoCharges(),
        asked.get("book", [None])[0],
        asked.get("tf", [None])[0],
        calculated=calculated,
    )
    return TEMPLATES.env.get_template("_how_you_got_here.html").render(how=view)


def of(engine, login_id: str, query: str = "") -> str:
    """The card for a signed-up trader's record, as the loader reads it."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        trips, imp = loader.load_for(sess, trader)
        calculated = charge_record.known(sess, imp)
    return render(trips, imp, query, calculated)
