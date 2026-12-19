"""/sample: the report of an invented trader, open to anyone, read-only (TICKET-914).

Most people who hear about Scope don't have their broker export to hand, and the demo
upload sits behind an account and the consent page. This is the way in before either.

**One record, read once.** The demo tradebook goes through the ordinary upload path
(``routes_upload._ingest``) into one account kept for it, the first time anyone opens a
sample page, and again only when the file changes. Every figure is still the pipeline's.
A visitor gets the same pages the report routes draw, from that one record.

**Nothing per visitor.** No account, no cookie of ours, no row. The report routes are
told whose record to read (``request.state.sample_trader_id``) and, while they draw a
sample page, write nothing: no chapter marked opened, no feedback asked, no reading
beacon on the page. There is no POST route under /sample, so a form could not save even
if one were drawn.

**Never a real trader's data.** The record is chosen by the account kept for the
sample, never by the session, so a signed-in trader on /sample sees the invented
trader, and his own report is untouched. That account can't be signed into: its
password is a random secret thrown away, it is marked as development data so /admin
never counts it as a reader, and sign-up refuses its login id.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from services.production import demo
from services.production.accounts import auth
from services.production.api import door, routes_identity, routes_mirror, routes_upload
from services.production.api import scope_facts as SF
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()
logger = logging.getLogger(__name__)

LOGIN_ID = routes_identity.SAMPLE_LOGIN_ID
"""The account the sample is read into. Sign-up refuses it."""

PREFIX = "/sample"
_READING = threading.Lock()


def _file_sha256() -> str:
    return hashlib.sha256(demo.FILE.read_bytes()).hexdigest()


def sample_trader_id(request: Request) -> int:
    """The sample account, read from the demo file if it isn't yet, or if the file changed."""
    sha = _file_sha256()
    with _READING, make_session(request.app.state.engine) as sess:
        trader = sess.scalars(
            select(m.Trader).where(
                m.Trader.login_id == LOGIN_ID, m.Trader.development_data.is_(True)
            )
        ).first()
        if trader is None:
            trader = m.Trader(
                display_name="Sample trader",
                login_id=LOGIN_ID,
                password_hash=auth.hash_password(secrets.token_urlsafe(48)),
                created_at=datetime.now(UTC),
                development_data=True,
            )
            sess.add(trader)
            sess.commit()
        current = demo.current_import(sess, trader)
        # import.raw_file_id is a non-null foreign key, so its file is there
        read = (
            current is not None
            and cast(m.RawFile, sess.get(m.RawFile, current.raw_file_id)).sha256 == sha
        )
        if not read:
            routes_upload._ingest(
                request,
                sess,
                trader,
                files=[(demo.FILE.read_bytes(), demo.FILE_NAME)],
                export_date=demo.EXPORT_DATE,
                source_account=demo.ACCOUNT,
            )
        return trader.id


_PREVIEW: dict[str, dict] = {}
"""The door's look at the sample report, by the demo file's hash: computed once per file."""


def door_preview(request: Request) -> dict | None:
    """The sample report's dial and opening sentence, for the door: the pipeline's own figures
    for the invented trader, never a visitor's. None if it cannot be drawn: the door never
    fails for it."""
    try:
        sha = _file_sha256()
        if sha in _PREVIEW:
            return _PREVIEW[sha]
        request.state.sample_trader_id = sample_trader_id(request)
        try:
            early, record = routes_mirror.load_record(request)
        finally:
            request.state.sample_trader_id = None
        if early is not None or record is None:
            return None
        _trips, imp, ctx = record
        home = SF.home_context(ctx, imp)
        figs = SF.facts(ctx, imp)
        rows = {row["key"]: row for row in SF.after_a_loss_rows(figs)}
        _PREVIEW[sha] = {
            "view": home["view"],
            "verdict": home["verdict"],
            "record_total": home["record_total"],
            "record_books": home["record_books"],
            "answers": {c["number"]: c["answer"] for c in home["chapters"]},
            "facts": {k: figs[k] for k in ("back-in", "worst-days", "math", "run")},
            "back_in": rows.get("back-in"),
        }
        return _PREVIEW[sha]
    except Exception:  # the door shows without it
        logger.exception("door: the sample preview could not be drawn")
        return None


def _as_sample(request: Request, draw) -> Response:
    """Draw a report page from the sample's record, with every link kept inside /sample."""
    request.state.sample_trader_id = sample_trader_id(request)
    response = draw()
    if isinstance(response, RedirectResponse):
        location = response.headers["location"]
        if location.startswith("/mirror"):
            return RedirectResponse(
                PREFIX + location.removeprefix("/mirror"), status_code=response.status_code
            )
        return response
    body = response.body.decode("utf-8")
    for attribute in ("href", "action"):
        body = body.replace(f'{attribute}="/mirror', f'{attribute}="{PREFIX}')
    return HTMLResponse(body, status_code=response.status_code)


@router.get(PREFIX, response_class=HTMLResponse)
def sample_home(request: Request):
    # The sample's home is the one sample page a pasted link shows a card for (door.card);
    # its other pages, and /mirror drawn for a trader, carry none.
    request.state.link_card = door.card(request)
    return _as_sample(request, lambda: routes_mirror.scope_home(request))


@router.get(PREFIX + "/chapter/{n}", response_class=HTMLResponse)
def sample_chapter(request: Request, n: int):
    return _as_sample(request, lambda: routes_mirror.scope_chapter(request, n))


@router.get(PREFIX + "/fact/{key}", response_class=HTMLResponse)
def sample_fact(request: Request, key: str):
    return _as_sample(request, lambda: routes_mirror.scope_fact(request, key))


@router.get(PREFIX + "/day/{iso}", response_class=HTMLResponse)
def sample_day(request: Request, iso: str):
    """A day of the sample, as any report date opens it: its trades, read-only, no Journal."""
    return _as_sample(request, lambda: routes_mirror.trading_day(request, iso))


@router.get(PREFIX + "/fact/{key}/trades", response_class=HTMLResponse)
def sample_fact_trades(request: Request, key: str):
    return _as_sample(request, lambda: routes_mirror.scope_fact_trades(request, key))
