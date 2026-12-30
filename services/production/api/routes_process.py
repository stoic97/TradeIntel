"""Your process, at /process: the rows of ``process.ROWS`` over the report's own record, under the
report's year and book filter, as /numbers reads it. Beside each line, the figure from the reading
before this upload when he has one, past any reading of this upload's own file again
(``persist.reading_before_upload``). Nothing is computed here (process.build)."""

from __future__ import annotations

import dataclasses
from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup
from sqlalchemy import select

from services.production.api import process as P
from services.production.api import process_bars
from services.production.api import report_filter as RF
from services.production.api import scope_map as SM
from services.production.api.routes_identity import page
from services.production.api.routes_mirror import load_record
from services.production.ctr.intake import persist
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader

router = APIRouter()


def capital_told(sess, trader_id: int) -> Decimal | None:
    """The capital in his latest risk number, if he told us one."""
    row = sess.scalars(
        select(m.RiskBudgetDeclaration)
        .where(m.RiskBudgetDeclaration.trader_id == trader_id)
        .order_by(m.RiskBudgetDeclaration.declared_at.desc(), m.RiskBudgetDeclaration.id.desc())
        .limit(1)
    ).first()
    return row.capital_amount if row is not None and row.capital_amount else None


def with_missing(
    rows: list[P.Row], missing: frozenset[str]
) -> tuple[list[P.Row], frozenset[str], dict[str, str]]:
    """Where the record lacks a field a row reads (``scope_map.VIEW_FIELDS``), the row stays,
    with no figure, saying "Not in your file: <field>", after the rows with their data. A line
    tagged on its own ("process:size-after") keeps its label, as plain words (never a link into a
    page with nothing to show), and its state is a tag of its own beside it. A row with a line
    tagged on its own that reads none of them stays, its other lines each taking that state. Also
    the rows
    missing a field, and each such line's state by its key."""
    have, lack = [], []
    said: dict[str, str] = {}
    for row in rows:
        fields = SM.missing_for(f"process:{row.key}", missing)
        # A line tagged on its own that reads none of the missing fields keeps the row: the row's
        # other lines then take the row's state one by one (Day control's usual losing day).
        kept = any(
            f"process:{ln.key}" in SM.VIEW_FIELDS
            and ln.key != row.key
            and not SM.missing_for(f"process:{ln.key}", missing)
            for ln in row.lines
        )
        if fields and not kept:
            lack.append(
                dataclasses.replace(row, lines=(), notes=(), empty=SM.missing_words(fields))
            )
            continue
        lines = []
        for line in row.lines:
            view = f"process:{line.key}"
            lacks = SM.missing_for(view, missing) if view in SM.VIEW_FIELDS else fields
            if lacks:
                plain = tuple(
                    Markup(p).striptags() if isinstance(p, Markup) else p for p in line.parts
                )
                line = dataclasses.replace(line, parts=plain, sets={})
                said[line.key] = SM.missing_words(lacks)
            lines.append(line)
        have.append(dataclasses.replace(row, lines=tuple(lines)))
    return have + lack, frozenset(r.key for r in lack), said


@router.get("/process", response_class=HTMLResponse)
def your_process(request: Request):
    early, record = load_record(request)
    if early is not None:
        return early
    trips, imp, _context = record
    earlier = None
    with make_session(request.app.state.engine) as sess:
        capital = capital_told(sess, imp.trader_id)
        figures = process_bars.stored(sess, imp.id)
        ranges = process_bars.ranges(sess, imp.id)
        before = persist.reading_before_upload(sess, imp)
        if before is not None:
            trader = sess.get(m.Trader, imp.trader_id)
            assert trader is not None  # import.trader_id is a non-null foreign key
            old, _imp = loader.load_for(sess, trader, imp=before, current=False)
            chosen = RF.valid(RF.decode(request.cookies.get(RF.COOKIE)), old, None)
            earlier = P.Reading(
                RF.apply(old, chosen, None),
                capital=capital,
                figures=process_bars.stored(sess, before.id),
                ranges=process_bars.ranges(sess, before.id),
            )
    reading = P.Reading(trips, capital=capital, figures=figures, ranges=ranges)
    rows = P.build(reading, earlier)
    missing = SM.fields_missing(reading.trips)
    rows, missing_rows, missing_lines = with_missing(rows, missing)
    return page(
        request,
        "process.html",
        title="Your process",
        imp=imp,
        rows=rows,
        trades=len(reading.trips),
        held=P.held_line(reading),
        missing_rows=missing_rows,
        missing_lines=missing_lines,
        missing_fields=missing,  # its fix lines (routes_identity)
        earlier=earlier is not None,
    )
