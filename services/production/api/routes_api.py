"""Scope API v1: an account's own system sends its broker files and reads its
figures back, with a key made on /account.

- ``POST /api/v1/tradebooks``: one broker file, read into the key's own account through the web
  upload's own checks and its one path (``routes_upload._ingest``). ``delete=after`` answers
  the figures and then keeps nothing: every file and everything built from them goes.
- ``GET /api/v1/report``: the account's figures, the same the pages show: the result (after the
  charges Scope counts, where it counts them) and before charges, the option and other split,
  each book, the opening sentence, every fact's figure.
- ``DELETE /api/v1/tradebooks``: every file and everything built from them, at any time. The
  account, its consent and its keys stay.

A key acts as its account and reads only its own trades (the SEBI working rule). Every answer
is JSON; an error says what to do in one sentence and never carries an exception's text. The
API is described on plusev.in/developers (rikk, 20 Dec 2026: the website serves the docs, the
app serves only the calls).
"""

from __future__ import annotations

import hashlib
import html
import logging
import re
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select

from services.production.accounts import api_keys, deletion
from services.production.api import limits, routes_upload, scope_map
from services.production.api import scope_facts as SF
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import account_page, current_trader, require_csrf
from services.production.api.routes_mirror import whole_record
from services.production.charges import record as charge_record
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.profiles.registry import UnknownInstrument
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import constants as k
from services.production.mirror import loader
from services.production.mirror import metrics as mx

router = APIRouter()
log = logging.getLogger(__name__)

NOT_VALID = "This key is not valid. Make a new one on your Scope account page."
NO_CONSENT = (
    "This account has not given its consent to Scope reading its files. "
    "Give it once on the web, at scope.plusev.in/consent."
)
CONFIRM_COLUMNS = (
    "Scope can't read this file's columns yet. Upload it once on the web and confirm its "
    "columns once; after that, files like it are read here too."
)
NOT_OPEN = "Scope doesn't read files from this broker yet."
NOT_READY = (
    "Scope read the file but can't size its trades yet. Open the account on the web to see why."
)
NO_RECORD = "This account has no tradebook read yet. Send one to /api/v1/tradebooks."


def _error(status: int, sentence: str) -> JSONResponse:
    return JSONResponse({"error": sentence}, status_code=status)


def _presented(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _rupees(value: Decimal) -> int | float:
    """A rupee figure as JSON: whole rupees as an integer, paise as a decimal."""
    return int(value) if value == value.to_integral_value() else float(round(value, 2))


def _sentence(verdict: mx.Verdict) -> str:
    """The report's opening sentence, from the template every page says it with."""
    from services.production.api.app import TEMPLATES  # the app builds the env it reads

    macros: Any = TEMPLATES.env.get_template("_verdict.html").module  # its macros, by name
    said = macros.verdict_sentence(verdict)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(said)))).strip()


def report_of(request: Request, sess, trader: m.Trader) -> dict | None:
    """The account's figures over its whole record, or None before any trade was read."""
    trips, imp = loader.load_for(sess, trader)
    if not trips or imp is None:
        return None
    verdict = mx.verdict(trips)
    figs = SF.facts(whole_record(sess, trader, trips, imp), imp)
    base = str(request.base_url).rstrip("/")
    facts = []
    for chapter in scope_map.CHAPTERS:
        for fact in chapter.facts:
            fig = figs[fact.key]
            wedge = fig.get("wedge") or {}
            label = wedge.get("label") or ""
            facts.append(
                {
                    "chapter": chapter.number,
                    "chapter_name": chapter.name,
                    "key": fact.key,
                    "title": fig["title"],
                    "figure": wedge.get("figure", ""),
                    "says": " ".join(label if isinstance(label, list) else str(label).split("\n")),
                    "state": fig["state"] or "read",
                    "url": f"{base}/mirror/fact/{fact.key}",
                }
            )
    gross = sum((t.gross if t.gross is not None else t.net for t in trips), Decimal(0))
    return {
        "result": _rupees(verdict.options_net + verdict.others_net),
        "result_before_charges": _rupees(gross),
        "charges_counted": charge_record.known(sess, imp),
        "currency": "INR",
        "trades": len(trips),
        "options": {"net": _rupees(verdict.options_net), "trades": verdict.options_trades},
        "stocks_etfs_futures": {
            "net": _rupees(verdict.others_net),
            "trades": verdict.others_trades,
        },
        "books": [
            {"book": b.label, "net": _rupees(b.net), "trades": b.trades} for b in verdict.books
        ],
        "sentence": _sentence(verdict),
        "facts": facts,
        "read_from_rows": imp.rows_in,
        "url": f"{base}/mirror",
    }


# ---------- /account: make and revoke a key, one tap each


@router.post("/account/api-keys", response_class=HTMLResponse)
def make_api_key(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        key = api_keys.make(sess, trader)
        sess.commit()
        shown = account_page(request, sess, trader, new_key=key)
    # The page with the key is never stored: not in the browser's cache, not by a proxy, and Back
    # does not bring it up again from a cache.
    shown.headers["Cache-Control"] = "no-store"
    return shown


@router.post("/account/api-keys/{key_id}/revoke")
def revoke_api_key(request: Request, key_id: int, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        api_keys.revoke(sess, trader, key_id)
        sess.commit()
    return RedirectResponse("/account#api-keys", status_code=303)


# ---------- /api/v1


@router.post("/api/v1/tradebooks")
async def send_tradebook(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008 - FastAPI declares uploads this way
    delete: str | None = None,
):
    with make_session(request.app.state.engine) as sess:
        trader = api_keys.account_for(sess, _presented(request))
        if trader is None:
            return _error(401, NOT_VALID)
        sess.commit()  # when the key was last used
        if not has_diagnosis_consent(sess, trader):
            return _error(403, NO_CONSENT)
        refusal = limits.upload_refusal(request, sess, trader, adding=1)
        if refusal is not None:
            return limits.with_retry_after(
                _error(refusal.status_code, refusal.sentence), refusal.retry_after
            )
        content = await file.read(k.MAX_UPLOAD_BYTES + 1)
        if len(content) > k.MAX_UPLOAD_BYTES:
            limits.count_refusal(request, limits.FILE_TOO_LARGE)
            return _error(413, limits.TOO_LARGE)
        digest = hashlib.sha256(content).hexdigest()
        if routes_upload._first_upload(sess, trader, digest) is not None:
            limits.count_refusal(request, limits.SAME_FILE)
            sentence, _ = routes_upload._same_file_again(sess, trader, digest)
            return _error(409, sentence)
        text = pl.text_of(content)
        if oc.select_adapter(text) is None:
            # A broker with no checked reader: its columns are confirmed with taps, on the web.
            routes_upload._keep_unknown_headers(sess, [text])
            sess.commit()
            return _error(409, CONFIRM_COLUMNS)
        before = (
            sess.scalar(select(func.max(m.Import.id)).where(m.Import.trader_id == trader.id)) or 0
        )
        name = file.filename or "tradebook.csv"
        try:
            read = routes_upload._ingest(
                request, sess, trader, files=[(content, name)], export_date=None, source_account="A"
            )
        except (UnknownInstrument, loader.MisdeclaredQuantityUnit):
            log.info("api upload not ready trader=%s", trader.id)
            return _error(422, NOT_READY)
        if read.status_code == 503:
            return _error(503, NOT_OPEN)
        imp = sess.scalars(
            select(m.Import)
            .where(m.Import.trader_id == trader.id, m.Import.id > before)
            .order_by(m.Import.id.desc())
        ).first()
        if imp is None:  # nothing was written: never a guess
            return _error(
                500, "Scope could not read this file. Try again, or upload it on the web."
            )
        answer = {
            "file": name,
            "rows_in": imp.rows_in,
            "rows_read": imp.rows_parsed,
            "trades": imp.trips_reconstructed,
            "outcome": imp.outcome.value,
        }
        if delete == "after":
            answer["report"] = report_of(request, sess, trader)
            deletion.remove_records(sess, routes_upload._store(request), trader=trader)
            sess.commit()
            return JSONResponse({**answer, "kept": False}, status_code=200)
        base = str(request.base_url).rstrip("/")
        return JSONResponse(
            {
                "import_id": imp.id,
                **answer,
                "report": f"{base}/api/v1/report",
                "kept": True,
            },
            status_code=201,
        )


@router.get("/api/v1/report")
def read_report(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = api_keys.account_for(sess, _presented(request))
        if trader is None:
            return _error(401, NOT_VALID)
        sess.commit()
        if not has_diagnosis_consent(sess, trader):
            return _error(403, NO_CONSENT)
        try:
            report = report_of(request, sess, trader)
        except (UnknownInstrument, loader.MisdeclaredQuantityUnit):
            return _error(422, NOT_READY)
        if report is None:
            return _error(404, NO_RECORD)
        return JSONResponse(report)


@router.delete("/api/v1/tradebooks")
def delete_tradebooks(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = api_keys.account_for(sess, _presented(request))
        if trader is None:
            return _error(401, NOT_VALID)
        deletion.remove_records(sess, routes_upload._store(request), trader=trader)
        sess.commit()
        return JSONResponse({"deleted": True})
