"""The said-after block (``_said_after.html``) as it renders for the fixture's trader, read from
his stored answers. TICKET-1387 took the block off /journals (the Journal tab draws the
prototype's tracker instead); the counts and words the block was pinned by are read here, on the
partial itself, so they stay checked while the partial and ``sections.said_after`` remain."""

from __future__ import annotations

from sqlalchemy import select

from services.production.api import routes_journal
from services.production.api.app import TEMPLATES
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields, sections


def said_after_block(engine) -> str:
    with make_session(engine) as sess:
        journal = sess.scalars(select(m.Journal)).first()
        trader = sess.get(m.Trader, journal.trader_id)
        record = routes_journal._record(sess, trader)
        blocks = sections.said_after(record, fields.answers_by_trip(sess, trader))
    return TEMPLATES.env.get_template("_said_after.html").render(said_after=blocks)
