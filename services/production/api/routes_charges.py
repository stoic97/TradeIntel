"""The optional second step after an upload: the broker's own charges file (TICKET-828).

A record, not a calculation. What the file states is kept in its own insert-only row and
read beside the record. Nothing here writes to a trip or an import: ``fees_available``
is what the tradebook said.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import cast

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.api import charges_line, limits
from services.production.api import charges_words as words
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.api.routes_upload import (
    _READING_AGAIN,
    _owned_import,
    _store,
    charges_open,
    read_current_again,
)
from services.production.charges import brokerage, compute, declared, record, statement
from services.production.charges import waterfall as W
from services.production.ctr.intake import confirmed as cols
from services.production.ctr.intake import outcomes, persist
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import constants as k
from services.production.mirror import loader

router = APIRouter()

PICKS = (Decimal(0), Decimal(10), Decimal(15), Decimal(20))
"""The rupees per executed order offered as one tap each; any other figure is typed."""


def _early(request: Request, sess, import_id: int):
    """(the page to show instead, None), or (None, (trader, import))."""
    trader = current_trader(request, sess)
    if trader is None:
        return RedirectResponse("/login", status_code=303), None
    if not has_diagnosis_consent(sess, trader):
        return RedirectResponse("/consent", status_code=303), None
    imp = _owned_import(sess, trader, import_id)
    if imp is None:
        return page(request, "404.html", status_code=404, title="Not found"), None
    return None, (trader, imp)


@dataclass(frozen=True)
class PlanLine:
    """One broker plan as his record uses it: the figures, and the kind of trade."""

    kind: str
    flat: Decimal
    pct: str | None
    minimum: Decimal | None
    min_pct: str | None


@dataclass(frozen=True)
class BrokerageView:
    broker: str
    name: str
    read_on: str
    lines: list[PlanLine]
    own: Decimal | None
    """The figure in force for this broker, None where he has none (or cleared it)."""


def _percent(fraction: Decimal | None) -> str | None:
    return None if fraction is None else format((fraction * 100).normalize(), "f")


def brokerage_view(sess, trader: m.Trader, imp: m.Import) -> BrokerageView | None:
    """The broker of his record, its published plan per kind of trade he made, and his figure.

    None where we have no plan for the broker. The kinds are the ones this import's trades are
    priced under, in the plan table's own order.
    """
    preset = charges_line.preset_of(imp)
    if preset is None:
        return None
    used = {
        compute.plan_kind(t.exchange, t.segment, t.entry_ts, t.exit_ts)
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id))
    }
    lines = [
        PlanLine(
            kind=kind,
            flat=plan.flat,
            pct=_percent(plan.pct),
            minimum=plan.min,
            min_pct=_percent(plan.min_pct),
        )
        for kind in brokerage.KINDS
        if kind in used and (plan := preset.plans.get(kind))
    ]
    mine = declared.in_force(sess, trader).get(preset.broker)
    return BrokerageView(
        broker=preset.broker,
        name=preset.name,
        read_on=preset.read_on,
        lines=lines,
        own=mine.per_order if mine else None,
    )


def own_view(sess, trader: m.Trader, imp: m.Import) -> dict | None:
    """The step's figures where his charges are his broker's own, from the file he uploaded or
    his connection: the result before them, their total under their own label, any the rate
    table worked out beside them (a joined record's trade-level days), and the result after.
    Read from the waterfall, so the step and "Where the money went" say the same figures. None
    where they are not his broker's own."""
    via = record.own_charges(sess, imp)
    broker = record.broker_name(imp) if via else None
    if via is None or broker is None:
        return None
    entries = W.load(sess, trader, imp)
    wf = W.build(entries, None)
    own = sum((s.amount for s in wf.steps if s.key == "own"), Decimal(0))
    # a connection's trades its broker sent with no charges: theirs were worked out, counted
    worked_out = sum(1 for e in entries if e.source == "calculated") if via == "connection" else 0
    return {
        "label": W.own_name(broker, via),
        "already": words.OWN_ALREADY[via].format(broker=broker),
        "before": wf.before,
        "own": own,
        "other": wf.charges - own,
        "after": wf.after,
        "worked_out": words.worked_out_line(broker, worked_out, outcomes.unit_of(imp)),
    }


def _step(
    request: Request,
    sess,
    trader: m.Trader,
    imp: m.Import,
    status_code=200,
    error=None,
    done: str | None = None,
):
    if imp.fees_available or not imp.trips_reconstructed:
        return RedirectResponse(f"/imports/{imp.id}", status_code=303)
    no_reader_line = _no_reader_line(sess, imp)
    mine = brokerage_view(sess, trader, imp)
    calc = charges_line.of(sess, imp)
    own = own_view(sess, trader, imp)
    if own is not None and not own["other"]:
        mine = None  # his broker's own figures: no brokerage of ours is in them
    # Said from the record, never from the address: the figure shown is the one in force.
    saved = mine if (mine is not None and done == mine.broker) else None
    plan_lines = (
        [words.plan_line(mine.name, mine.read_on, line) for line in mine.lines] if mine else []
    )
    return page(
        request,
        "charges.html",
        status_code=status_code,
        title=words.STEP_TITLE if calc or own else "Add charges",
        imp=imp,
        calc=calc,
        own=own,
        picks=PICKS,
        gross=record.gross_of(sess, imp),
        charges=record.build(sess, trader, imp),
        file_open=charges_open(request) and no_reader_line is None,
        no_reader_line=no_reader_line,
        error=error,
        words=words,
        mine=mine,
        saved=saved,
        saved_line=words.saved_line(saved.name, saved.own) if saved else None,
        plan_lines=plan_lines,
    )


def _no_reader_line(sess, imp: m.Import) -> str | None:
    """What the step says in place of a charges file, for a reading made from the columns he
    confirmed: no charges are added to it until a checked reader reads his broker's file
    (``record.build``), so no file is offered. None for every other reading."""
    broker = cols.broker_name_of(sess, imp)
    return words.NO_CHECKED_READER.format(broker=broker) if broker is not None else None


@router.get("/imports/{import_id}/charges", response_class=HTMLResponse)
def add_charges(request: Request, import_id: int, done: str | None = None):
    with make_session(request.app.state.engine) as sess:
        early, found = _early(request, sess, import_id)
        if early is not None:
            return early
        # with no early page, found is (trader, import)
        return _step(request, sess, *cast(tuple[m.Trader, m.Import], found), done=done)


@router.post("/imports/{import_id}/charges")
async def add_file(
    request: Request,
    import_id: int,
    file: UploadFile = File(...),  # noqa: B008 - FastAPI declares uploads this way
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        early, found = _early(request, sess, import_id)
        if early is not None:
            return early
        trader, imp = found
        if _no_reader_line(sess, imp) is not None or record.own_charges(sess, imp) is not None:
            return _step(request, sess, trader, imp, status_code=400, error=words.NOTHING_ADDED)
        if not charges_open(request):
            limits.count_refusal(request, limits.UNVERIFIED_MAP)
            return page(
                request, "upload_closed.html", status_code=503, title="Not open for your broker yet"
            )

        def refuse(error: str):
            return _step(request, sess, trader, imp, status_code=400, error=error)

        refusal = limits.upload_refusal(request, sess, trader)
        if refusal is not None:
            return limits.with_retry_after(
                _step(
                    request,
                    sess,
                    trader,
                    imp,
                    status_code=refusal.status_code,
                    error=refusal.sentence,
                ),
                refusal.retry_after,
            )

        content = await file.read(k.MAX_UPLOAD_BYTES + 1)
        if len(content) > k.MAX_UPLOAD_BYTES:
            limits.count_refusal(request, limits.FILE_TOO_LARGE)
            return refuse("That file is larger than we take.")
        try:
            days = statement.parse(content)
        except statement.Unreadable as exc:
            return refuse(str(exc))
        if not days.keys() & record.trading_days(sess, imp):
            return refuse("None of the days in that file are in your upload. Nothing was added.")
        digest = hashlib.sha256(content).hexdigest()
        if sess.scalars(
            select(m.RawFile).where(m.RawFile.trader_id == trader.id, m.RawFile.sha256 == digest)
        ).first():
            limits.count_refusal(request, limits.SAME_FILE)
            return refuse("You have already uploaded this exact file. Nothing was added.")

        stored = _store(request).put(content)
        raw = m.RawFile(
            trader_id=trader.id,
            sha256=stored.sha256,
            original_name=file.filename or "charges.csv",
            size=stored.size,
            stored_path=str(stored.path),
            uploaded_at=datetime.now(UTC),
        )
        sess.add(raw)
        sess.flush()
        record.record_statement(sess, trader, raw, statement.READER_ID, days)
        sess.commit()
        return RedirectResponse(f"/imports/{imp.id}/charges", status_code=303)


def _figure(typed: str) -> Decimal | None:
    """A rupee amount of zero or more, or None where what he typed is not one."""
    try:
        value = Decimal(typed)
    except InvalidOperation:
        return None
    return value if value.is_finite() and value >= 0 else None


@router.post("/imports/{import_id}/brokerage")
def set_brokerage(
    request: Request,
    import_id: int,
    csrf_token: str = Form(None),
    broker: str = Form(""),
    per_order: str = Form(""),
):
    """His own brokerage per executed order for his broker, or none.

    A figure, zero included, is a new declaration. An empty field clears the figure in force
    with a declaration of its own, and writes nothing where none is in force: an empty field is
    not zero. Then his current import is read again at the figure. That is not a no-op read
    like read_again's refusal guards against: a figure change moves the reading's digest.
    Nothing is written unless the new reading is.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with _READING_AGAIN, make_session(request.app.state.engine) as sess:
        early, found = _early(request, sess, import_id)
        if early is not None:
            return early
        trader, imp = found
        mine = brokerage_view(sess, trader, imp)
        if mine is None or broker != mine.broker:
            return _step(request, sess, trader, imp, status_code=400, error=words.NOT_YOUR_BROKER)
        typed = per_order.strip()
        figure = _figure(typed) if typed else None
        if typed and figure is None:
            return _step(request, sess, trader, imp, status_code=400, error=words.NOT_A_FIGURE)
        if not typed and mine.own is None:
            return RedirectResponse(f"/imports/{imp.id}/charges", status_code=303)
        current = loader.current_import(sess, trader)
        if current is None or not persist.same_file(sess, imp, current):
            return page(request, "404.html", status_code=404, title="Not found")
        declared.declare(sess, trader, mine.broker, figure)
        read = read_current_again(request, sess, trader, current)
        if read.status_code != 303:
            return read
        return RedirectResponse(
            f"{read.headers['location']}/charges?done={mine.broker}", status_code=303
        )
