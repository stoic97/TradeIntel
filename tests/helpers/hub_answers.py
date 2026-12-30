"""Moved out of tests/unit/api/test_hub_answers.py by TICKET-945, so that no test file imports another."""

from __future__ import annotations

from services.production.api import scope_facts as SF
from tests.helpers.scope_chapters import TRIPS as FORTY

CTX = SF.record_context(FORTY)

# The chapters' answers, one row per chapter, as Scope home drew them before its first page told
# one story (26 Dec 2026): the answers are kept for the chapters' own story, so the rules about
# them still read the answer partial, on the same record a page reads.
HUB_ROWS = (
    '{% for c in chapters %}<li class="home__chapter"><p class="home__chapter-head">'
    '<a class="home__chapter-link" href="{{ c.href }}">{{ c.number }} · {{ c.name }}</a></p>'
    '<p class="body">{% include "scope/_hub_answer.html" %}</p></li>{% endfor %}'
)


def hub_rows(ctx: dict, imp, opened=frozenset(), number=None) -> str:
    """The chapters' answers over one record context."""
    from tests.unit.api.templating import template_env

    return (
        template_env()
        .from_string(HUB_ROWS)
        .render(title="Scope", imp=imp, **SF.home_context(ctx, imp, opened, number=number))
    )


def hub_of(login_id: str) -> str:
    """The chapters' answers over a signed-up trader's record, as /mirror reads it (every trade,
    no report filter): his trades, his import, his stored charges."""
    import os

    from sqlalchemy import select

    from services.production.charges import waterfall
    from services.production.ctr.intake import outcomes
    from services.production.db import models as m
    from services.production.db.session import make_engine, make_session
    from services.production.mirror import loader

    with make_session(make_engine(os.environ["SCOPE_DB"])) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
        trips, imp = loader.load_for(sess, trader)
        wf = waterfall.build(waterfall.load(sess, trader, imp), trips)
        ctx = SF.record_context(trips, wf, outcomes.unit_of(imp))
        return hub_rows(ctx, imp)
