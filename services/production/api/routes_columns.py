"""Which column is which: the step between dropping a file from a broker Scope has no checked
reader for and reading it (``intake.confirmed``).

The founder's ruling on the broker-connect epic (18 Dec 2026): Scope shows its pick for the
symbol, buy or sell, quantity, price, date and time columns, and the trader confirms or changes
each one by tapping a column header. Nothing is typed: a tap posts the column's place in the
header, never a name, and anything else is refused. Nothing is read until every column is
confirmed; then one more tap reads the files through the same intake as every upload
(``routes_upload._ingest``).

Every route checks ownership: a map that is not his is a 404, as an import is.
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.accounts.file_store import CannotDecrypt, NoSuchFile
from services.production.api import routes_upload as up
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.ctr.adapters import filemap
from services.production.ctr.intake import confirmed, workbook
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

SAMPLE_ROWS = 3
"""Rows of his own file shown under the headers, so he can see which column is which."""

TAKEN = "That column is already the {label}. Change the {label} first."
NOT_YET = "Confirm every column first. Nothing was read."
NOT_A_COLUMN = "Tap one of the column headers."
NOT_A_UNIT = "Tap lots or units."
IST = "Times are read as India time (IST)."
"""New words, pending D9 (IST is the founder's ruling's own sentence, 19 Dec 2026)."""

SHOWN = {
    confirmed.IN_DATE: "In the date column",
    confirmed.NO_EXCHANGE: "No exchange column",
    confirmed.LOTS: "Lots",
    confirmed.UNITS: "Units",
}


def _owned(sess, trader: m.Trader, map_id: int) -> m.ColumnMap | None:
    row = sess.get(m.ColumnMap, map_id)
    return row if row is not None and row.trader_id == trader.id else None


def _contents(request: Request, sess, row: m.ColumnMap) -> list[bytes]:
    """The files waiting on this map, as sent. A file the store can't give back is left out."""
    out = []
    for raw_id in confirmed.pending_files(row):
        raw = sess.get(m.RawFile, raw_id)
        if raw is None:
            continue
        try:
            out.append(up._store(request).get(raw.sha256))
        except (NoSuchFile, CannotDecrypt):
            continue
    return out


def _samples(request: Request, sess, row: m.ColumnMap, header: tuple[str, ...]) -> list[list[str]]:
    """The first rows under the header of the first file he sent, cell by cell."""
    files = confirmed.pending_files(row)
    raw = sess.get(m.RawFile, files[0]) if files else None
    if raw is None:
        return []
    try:
        content = up._store(request).get(raw.sha256)
    except (NoSuchFile, CannotDecrypt):
        return []
    text = workbook.text_of(content, lambda cells: cells == header)
    rows = list(csv.reader(text.splitlines()[1 : 1 + SAMPLE_ROWS]))
    return [(r + [""] * len(header))[: len(header)] for r in rows]


def _page(
    request: Request,
    sess,
    row: m.ColumnMap,
    *,
    active: str | None = None,
    error: str | None = None,
    status_code: int = 200,
):
    header = tuple(json.loads(row.header))
    done: dict[str, str] = json.loads(row.columns)
    picks = confirmed.proposals(header)
    if not done.get(confirmed.UNIT):
        # Scope's pick for lots or units needs his columns, so it is worked out once they are.
        picks[confirmed.UNIT] = confirmed.unit_pick(done, _contents(request, sess, row))
    if active not in confirmed.ROLES:
        active = next((r for r in confirmed.ROLES if not done.get(r)), None)

    def shown(column: str | None) -> str | None:
        return SHOWN.get(column, column) if column else column

    fields = [
        {
            "role": role,
            "label": confirmed.LABELS[role],
            "confirmed": bool(done.get(role)),
            "column": shown(done.get(role) or picks[role]),
            "note": IST if role == "time" else "",
        }
        for role in confirmed.ROLES
    ]
    current = (done.get(active) or picks[active]) if active else None
    can_tap = confirmed.tappable(header)
    columns = [
        {"at": at, "name": name, "tappable": can_tap[at], "picked": name == current}
        for at, name in enumerate(header)
    ]
    return page(
        request,
        "upload_columns.html",
        status_code=status_code,
        title="Which column is which",
        map_id=row.id,
        broker=row.broker_name,
        fields=fields,
        active=active,
        active_label=confirmed.LABELS[active] if active else None,
        active_pick=shown(current),
        active_confirmed=bool(active and done.get(active)),
        time_in_date=current == confirmed.IN_DATE,
        no_exchange=current == confirmed.NO_EXCHANGE,
        unit_now=current if active == confirmed.UNIT else None,
        columns=columns,
        samples=_samples(request, sess, row, header),
        ready=confirmed.complete(done),
        error=error,
    )


def _signed_in(request: Request, sess):
    trader = current_trader(request, sess)
    if trader is None:
        return None, RedirectResponse("/login", status_code=303)
    if not has_diagnosis_consent(sess, trader):
        return None, RedirectResponse("/consent", status_code=303)
    return trader, None


@router.get("/upload/columns/{map_id}", response_class=HTMLResponse)
def columns_page(request: Request, map_id: int, field: str | None = None):
    """His file's headers, Scope's pick for each field, and the field he is on."""
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if trader is None:
            return away
        row = _owned(sess, trader, map_id)
        if row is None:
            return page(request, "404.html", status_code=404, title="Not found")
        if not row.pending:
            return RedirectResponse("/", status_code=303)
        return _page(request, sess, row, active=field)


@router.post("/upload/columns/{map_id}")
def confirm_column(
    request: Request,
    map_id: int,
    field: str = Form(...),
    column: str = Form(...),
    csrf_token: str = Form(None),
):
    """One field confirmed by a tap on a column header: its place in the header, never a name.
    The time can also be the date column's own, and the exchange none. The quantity's unit is
    one of two taps, lots or units."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if trader is None:
            return away
        row = _owned(sess, trader, map_id)
        if row is None or not row.pending:
            return page(request, "404.html", status_code=404, title="Not found")
        if field not in confirmed.ROLES:
            return _page(request, sess, row, error=NOT_A_COLUMN, status_code=400)
        header = tuple(json.loads(row.header))
        if field == confirmed.UNIT:
            if column not in (confirmed.LOTS, confirmed.UNITS):
                return _page(request, sess, row, active=field, error=NOT_A_UNIT, status_code=400)
            chosen = column
        elif field == "time" and column == confirmed.IN_DATE:
            chosen = confirmed.IN_DATE
        elif field == "exchange" and column == confirmed.NO_EXCHANGE:
            chosen = confirmed.NO_EXCHANGE
        else:
            if not column.isdigit() or int(column) >= len(header):
                return _page(request, sess, row, active=field, error=NOT_A_COLUMN, status_code=400)
            at = int(column)
            if not confirmed.tappable(header)[at]:
                return _page(request, sess, row, active=field, error=NOT_A_COLUMN, status_code=400)
            chosen = header[at]
        done: dict[str, str] = json.loads(row.columns)
        in_header = field in confirmed.COLUMNS and chosen in header
        for other, used in done.items():
            if in_header and other != field and other in confirmed.COLUMNS and used == chosen:
                return _page(
                    request,
                    sess,
                    row,
                    active=field,
                    error=TAKEN.format(label=confirmed.LABELS[other]),
                    status_code=400,
                )
        done[field] = chosen
        row.columns = json.dumps(done, sort_keys=True)
        sess.commit()
        return RedirectResponse(f"/upload/columns/{row.id}", status_code=303)


@router.post("/upload/columns/{map_id}/read")
def read_by_columns(request: Request, map_id: int, csrf_token: str = Form(None)):
    """Every column confirmed: his files are read from them, through the same intake as every
    upload. Until then, nothing is read."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = _signed_in(request, sess)
        if trader is None:
            return away
        row = _owned(sess, trader, map_id)
        if row is None or not row.pending:
            return page(request, "404.html", status_code=404, title="Not found")
        if not confirmed.complete(json.loads(row.columns)):
            return _page(request, sess, row, error=NOT_YET, status_code=400)
        try:
            reader = confirmed.reader(row)
        except filemap.InvalidFileMap:
            return _page(request, sess, row, error=NOT_YET, status_code=400)
        waiting = json.loads(row.pending)
        recorded = [sess.get(m.RawFile, raw_id) for raw_id in waiting["files"]]
        if any(raw is None for raw in recorded):
            return page(request, "404.html", status_code=404, title="Not found")
        row.pending = None
        row.confirmed_at = datetime.now(UTC)
        return up._ingest(
            request,
            sess,
            trader,
            files=[],
            export_date=waiting.get("export_date"),
            source_account="A",
            reader=reader,
            recorded=[raw for raw in recorded if raw is not None],
        )
