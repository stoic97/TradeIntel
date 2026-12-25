"""Upload, import review, duplicate confirmation.

The pipeline decides; this route carries a file to it and shows what came back.

Three things the route does that the pipeline cannot:

**It checks the cap before reading.** A file is refused on its declared size before
its bytes are parsed, because uploads are processed synchronously (ADR 007) and a
pathological file would otherwise hold the request open while being read.

**It refuses a byte-identical re-upload with a message.** Content-addressed storage
makes the second copy harmless, but silently accepting it would leave the trader
believing he had added something. When reconstruction has moved on since that file was
read, the message also offers to read the stored file again; he decides (TICKET-844).

**It checks ownership on every read.** An import that is not yours is a 404, not a
403: "that exists but isn't yours" is itself information about another trader.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from services.production import demo
from services.production.accounts import broker_connection as bc
from services.production.accounts import deletion
from services.production.accounts.file_store import CannotDecrypt, FileStore, NoSuchFile
from services.production.api import brokers, charges_line, formatting, limits, row_words
from services.production.api.routes_consent import (
    has_diagnosis_consent,
    trader_today,
    upload_page,
)
from services.production.api.routes_identity import (
    current_trader,
    page,
    record_is_clean,
    require_csrf,
)
from services.production.charges import record as charge_record
from services.production.charges import statement as charge_statement
from services.production.ctr.adapters import dhan_joined, filemap
from services.production.ctr.intake import confirmed as cols
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import persist, unknown_headers
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import constants as k
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.notify import day_in
from services.shared.schemas import scope_v1 as s

router = APIRouter()
logger = logging.getLogger(__name__)

_READING_AGAIN = threading.Lock()
COULD_NOT_OPEN = (
    "We could not open your stored file, so it was not read again. Nothing "
    "changed: your figures are still the ones from the last reading. The "
    "fault is ours, not your file's."
)
COULD_NOT_READ = (
    "The newer code could not read your stored file, so it was not read again. "
    "Nothing changed: your figures are still the ones from the last reading."
)


def _store(request: Request) -> FileStore:
    config = request.app.state.settings
    return FileStore(root=config.file_store, key=config.file_key)


def _code_version(request: Request) -> str:
    return request.app.state.code_version


def charges_open(request: Request) -> bool:
    """Whether a broker's charges file can be taken: not in production on an unchecked shape."""
    return charge_statement.VERIFIED or not request.app.state.settings.production


def _owned_import(sess, trader: m.Trader, import_id: int) -> m.Import | None:
    imp = sess.get(m.Import, import_id)
    if imp is None or imp.trader_id != trader.id:
        return None
    return imp


def _first_upload(sess, trader: m.Trader, digest: str) -> m.RawFile | None:
    """The first time he sent these bytes. Older confirmations wrote another row for them."""
    return sess.scalars(
        select(m.RawFile)
        .where(m.RawFile.trader_id == trader.id, m.RawFile.sha256 == digest)
        .order_by(m.RawFile.id)
    ).first()


def _when(raw: m.RawFile) -> str:
    return formatting.local_day(raw.uploaded_at)


def _same_file_again(sess, trader: m.Trader, digest: str) -> tuple[str, int | None]:
    """What to say when he sends bytes he has already sent, and any import to offer reading.

    Which file, when, and how many rows, because two exports from one account have nearly
    identical names. Never that he should go to his broker for a file he has. The offer is
    only for the file the report reads now, and only when this code would read it differently.
    """
    first = _first_upload(sess, trader, digest)
    assert first is not None  # the caller sends only a digest already stored for him
    named = f"You have already uploaded this exact file: {first.original_name}, on {_when(first)}"
    reading = sess.scalars(
        select(m.Import)
        .join(m.RawFile, m.Import.raw_file_id == m.RawFile.id)
        .where(m.Import.trader_id == trader.id, m.RawFile.sha256 == digest)
        .order_by(m.Import.id.desc())
    ).first()
    if reading is None:  # stored by the charges step, so it has no rows of a tradebook
        return f"{named}. Nothing was added.", None
    if reading.outcome is s.ImportOutcome.REJECTED:
        return f"{named}. We could not read it as a tradebook. Nothing was added.", None

    rows = f"{formatting.count(reading.rows_in)} {'row' if reading.rows_in == 1 else 'rows'}"
    said = f"{named}, {rows}. Nothing was added."
    current = loader.current_import(sess, trader)
    if current is None:
        return said, None
    read_now = persist.files_read(sess, current)
    if digest in {raw.sha256 for raw in read_now}:
        return said, current.id if pl.read_again_due(sess, current) else None
    # each file his current record reads is one of his uploads, so its first upload exists
    named_now = [cast(m.RawFile, _first_upload(sess, trader, raw.sha256)) for raw in read_now]
    reads = " and ".join(f"{raw.original_name}, from {_when(raw)}" for raw in named_now)
    return f"{said} Your record now reads {reads}.", None


def _make_current_again(request: Request, sess, trader: m.Trader, digest: str):
    """He sends a file he has sent before and his record reads a different one: sending it is
    asking for it, so it becomes his record again. A new reading of the stored file (as
    read-again makes, so nothing earlier changes and the day's upload limit doesn't count it),
    which is then his most recent import. None when there is nothing to make current: the
    record already reads this file, it was never read as a tradebook, or it cannot be read now;
    the caller then says what it always said."""
    reading = sess.scalars(
        select(m.Import)
        .join(m.RawFile, m.Import.raw_file_id == m.RawFile.id)
        .where(m.Import.trader_id == trader.id, m.RawFile.sha256 == digest)
        .order_by(m.Import.id.desc())
    ).first()
    if reading is None or reading.outcome is s.ImportOutcome.REJECTED:
        return None
    current = loader.current_import(sess, trader)
    if current is not None and digest in {r.sha256 for r in persist.files_read(sess, current)}:
        return None
    raw = sess.get(m.RawFile, reading.raw_file_id)
    try:
        plan = _read_stored(request, sess, trader, reading, raw)
    except Exception:  # cannot be read now: say what we always said, change nothing
        logger.exception("import %s: a file sent again could not be read", reading.id)
        return None
    if plan.outcome is s.ImportOutcome.REJECTED or not plan.trips:
        return None
    try:
        new_import = persist.write_reading(
            sess,
            trader=trader,
            plan=plan,
            raw=raw,
            reads=persist.files_read(sess, reading),
            source_account=reading.source_account,
        )
        sess.commit()
    except Exception:  # nothing committed: the record stays as it was
        sess.rollback()
        logger.exception("import %s: a file sent again could not be written", reading.id)
        return None
    # Then its Journal, as an upload does: a record Scope's lot data cannot size goes to the
    # page that says so, the same page the first sending of this file reached.
    written = gen.for_import(sess, trader=trader, lot_gap_raises=True)
    sess.commit()
    day_in.after_import(request.app, sess, trader, written)  # "Your day is in"; never raises
    # Home, where an upload with nothing to review lands, says which file his record reads.
    return RedirectResponse(f"/?again={new_import.id}", status_code=303)


SENT_AGAIN = "You sent {name} before, on {day}. Your record reads it again."
"""Home's note after a file sent again became his record (D9 on this ticket)."""


def sent_again_note(sess, trader: m.Trader, imp: m.Import, again: str | None) -> dict | None:
    """The note Home shows when he lands from sending a file again: only for the reading that
    sending made, while it is still his record, and only when an earlier reading of the same
    file exists. A hand-typed ?again= on any other reading says nothing."""
    if not again or again != str(imp.id):
        return None
    earlier = sess.scalars(
        select(m.Import.id).where(
            m.Import.trader_id == trader.id,
            m.Import.raw_file_id == imp.raw_file_id,
            m.Import.id < imp.id,
        )
    ).first()
    raw = sess.get(m.RawFile, imp.raw_file_id)
    first = _first_upload(sess, trader, raw.sha256) if raw is not None else None
    if earlier is None or first is None:
        return None
    return {"n": None, "after": SENT_AGAIN.format(name=raw.original_name, day=_when(first))}


DIFFERENT_BROKERS = (
    "These files come from different brokers. Drop one broker's files at a time. Nothing was added."
)


NO_FILE = "Choose a file first. Nothing was added."
"""An upload with no file in it (D9-signed on the upload tab's ticket, 20 Dec 2026)."""


def _not_a_tradebook(name: str) -> str:
    return f"We could not read {name} as a tradebook. Nothing was added."


def _keep_unknown_headers(sess, texts: list[str]) -> None:
    """Each file no broker's map reads keeps its column names, for the next map
    (``unknown_headers``): only the header, never a row or the file's name. A PDF has none."""
    for text in texts:
        if oc.matching_adapters(text) or text.lstrip("\ufeff").startswith("%PDF-"):
            continue
        unknown_headers.note(sess, text)


DIFFERENT_LAYOUTS = (
    "These files have different columns. Drop the files that share one layout together. "
    "Nothing was added."
)
"""New words, pending D9: files dropped together for a broker with no checked reader are
confirmed once, so they must share their columns."""


def _closed(broker: str | None) -> str | None:
    """The sentence for a broker whose file is no list of trades (Sahi's P&L statement); None
    otherwise. Its file is not read, and not kept."""
    if broker in brokers.BY_KEY and brokers.BY_KEY[broker].closed:
        return brokers.BY_KEY[broker].closed
    return None


def _by_columns(broker: str | None, name: str | None) -> tuple[str, str] | None:
    """The broker's key and name, where step 1 named a broker with no checked reader: his file
    is then read from the columns he confirms (``intake.confirmed``). None otherwise."""
    chosen = brokers.chosen(broker, name)
    return (chosen["key"], chosen["name"]) if chosen and chosen["columns"] else None


def _checked(text: str) -> bool:
    """Whether a checked reader (a verified map) takes this file as it is."""
    adapter = oc.select_adapter(text)
    return adapter is not None and adapter.file_map().verified


def _to_columns(request: Request, row: m.ColumnMap):
    """On to the page where he confirms which column is which."""
    where = f"/upload/columns/{row.id}"
    if request.headers.get("HX-Request") == "true":
        return Response(status_code=200, headers={"HX-Redirect": where})
    return RedirectResponse(where, status_code=303)


def _await_columns(
    request: Request,
    sess,
    trader: m.Trader,
    dropped: list[tuple[bytes, str]],
    export_date: str | None,
    broker: tuple[str, str],
    again,
):
    """Keep the files and send him to confirm their columns; nothing is read yet.

    A PDF, a file with no header, and a P&L statement, a tax statement or a ledger are refused
    here as at any upload: no column he could tap would make them a list of trades."""
    headers: list[tuple[str, ...]] = []
    for content, name in dropped:
        if content.lstrip(b"\xef\xbb\xbf").startswith(b"%PDF-"):
            return again(400, oc.PDF_REFUSAL)
        header = cols.header_of(content)
        if header is None:
            _keep_unknown_headers(sess, [pl.text_of(content)])
            sess.commit()
            return again(400, _not_a_tradebook(name))
        looks = oc.describe(header)
        if looks != oc.describe(()):
            decision = oc.FormatDecision(
                outcome=s.ImportOutcome.REJECTED,
                looks_like=looks,
                missing=oc.first_missing(header) or "the trade-level detail we need",
            )
            return again(400, oc.rejection_for(decision))
        headers.append(header)
    if len({cols.key_of(h) for h in headers}) > 1:
        return again(400, DIFFERENT_LAYOUTS)
    _keep_unknown_headers(sess, [pl.text_of(content) for content, _ in dropped])
    store = _store(request)
    recorded = []
    for content, name in dropped:
        one = store.put(content)
        recorded.append(
            persist.record_file(
                sess,
                trader=trader,
                sha256=one.sha256,
                original_name=name,
                stored_path=str(one.path),
                size=one.size,
            )
        )
    row = cols.map_for(sess, trader, headers[0], *broker)
    row.pending = json.dumps(
        {"files": [raw.id for raw in recorded], "export_date": export_date or None}
    )
    sess.commit()
    return _to_columns(request, row)


@router.post("/upload")
async def upload_file(
    request: Request,
    # A form sent with no file chosen (the button is live without a script) arrives with no
    # part, or with an empty one, which comes as a string: both are refused in words below.
    file: list[UploadFile | str] | None = File(None),  # noqa: B008 - FastAPI declares uploads this way
    csrf_token: str = Form(None),
    export_date: str = Form(None),
    broker: str = Form(None),
    name: str = Form(None),
):
    """One file or several dropped together: several are one upload, read as one record, and
    each is kept as the file he sent. For a broker with no checked reader, the files wait for
    him to confirm their columns (``routes_columns``); nothing is read until he has."""
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)

        def again(status_code: int, error: str, **more):
            return upload_page(
                request, status_code=status_code, error=error, broker=broker, name=name, **more
            )

        refused = _closed(broker)
        if refused is not None:
            return again(400, refused)
        chosen = [one for one in file or [] if not isinstance(one, str) and one.filename]
        if not chosen:
            return again(400, NO_FILE)
        by_columns = _by_columns(broker, name)

        refusal = limits.upload_refusal(request, sess, trader, adding=len(chosen))
        if refusal is not None:
            return limits.with_retry_after(
                again(refusal.status_code, refusal.sentence), refusal.retry_after
            )

        if export_date:
            try:
                downloaded = date.fromisoformat(export_date)
            except ValueError:
                return again(400, "That is not a date.")
            if downloaded > trader_today():
                return again(
                    400, "That date is in the future. Put the day you downloaded this file."
                )

        dropped: list[tuple[bytes, str]] = []
        digests: set[str] = set()
        total = 0
        for one in chosen:
            content = await one.read(k.MAX_UPLOAD_BYTES + 1)
            if len(content) > k.MAX_UPLOAD_BYTES:
                limits.count_refusal(request, limits.FILE_TOO_LARGE)
                return again(400, limits.TOO_LARGE)
            total += len(content)
            digest = hashlib.sha256(content).hexdigest()
            if digest not in digests:  # the same file twice in one drop is one file
                digests.add(digest)
                dropped.append((content, one.filename or "tradebook.csv"))
        if total > k.MAX_UPLOAD_BYTES and len(dropped) > 1:
            limits.count_refusal(request, limits.FILE_TOO_LARGE)
            return again(400, limits.TOGETHER_TOO_LARGE)

        for content, _ in dropped:
            digest = hashlib.sha256(content).hexdigest()
            if _first_upload(sess, trader, digest) is not None:
                waiting = cols.pending_with(sess, trader, digest)
                if waiting is not None:  # sent before, still waiting on his columns
                    return _to_columns(request, waiting)
                if len(dropped) == 1:
                    made_current = _make_current_again(request, sess, trader, digest)
                    if made_current is not None:
                        return made_current
                limits.count_refusal(request, limits.SAME_FILE)
                sentence, offered = _same_file_again(sess, trader, digest)
                if len(dropped) > 1:
                    return again(400, f"{sentence} Drop the others again without it.")
                return again(400, sentence, read_again_id=offered)

        if by_columns is not None and not all(
            _checked(pl.text_of(content)) for content, _ in dropped
        ):
            return _await_columns(request, sess, trader, dropped, export_date, by_columns, again)

        if len(dropped) > 1:
            formats = set()
            for content, name in dropped:
                text = pl.text_of(content)
                adapter = oc.select_adapter(text)
                if adapter is None:
                    _keep_unknown_headers(sess, [text])
                    sess.commit()
                    return again(400, _not_a_tradebook(name))
                formats.add(adapter.adapter_id)
            # Dhan's two files make one record (dhan_joined); any other mix is two brokers.
            if len(formats) > 1 and not formats <= set(dhan_joined.FORMATS):
                return again(400, DIFFERENT_BROKERS)
        return _ingest(
            request,
            sess,
            trader,
            files=dropped,
            export_date=export_date or None,
            source_account="A",
        )


@router.post("/upload/demo")
def upload_demo(request: Request, csrf_token: str = Form(None)):
    """ "Try it with a demo file" (TICKET-842): the synthetic tradebook, as an upload.

    The ordinary path from here on (``_ingest``), under the demo's own source account.
    A second click opens the demo he already has, and once he has a real record the demo
    is not taken: it would become the record the report reads and hide his own.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        if demo.has_real_record(sess, trader):
            return RedirectResponse("/mirror", status_code=303)
        loaded = demo.demo_import(sess, trader)
        if loaded is not None:
            return RedirectResponse(f"/imports/{loaded.id}", status_code=303)
        return _ingest(
            request,
            sess,
            trader,
            files=[(demo.FILE.read_bytes(), demo.FILE_NAME)],
            export_date=demo.EXPORT_DATE,
            source_account=demo.ACCOUNT,
        )


def _texts_of(
    request: Request, sess, imp: m.Import, reader: oc.Adapter | None = None
) -> list[tuple[m.RawFile, str]]:
    """Every file a reading read, with its text, oldest first. ``reader`` is the trader's
    confirmed columns, where the files are read from them."""
    return [
        (raw, pl.text_of(_store(request).get(raw.sha256), reader))
        for raw in persist.files_read(sess, imp)
    ]


def _read_with(
    request: Request,
    sess,
    trader: m.Trader,
    text: str,
    source_account: str,
    reader: oc.Adapter | None = None,
) -> list[tuple[m.RawFile, str]]:
    """The record's files this upload is read together with (TICKET-926).

    A Groww trader's stocks and F&O come as two files with one header: the second is
    read with the first, not instead of it. ``pipeline.files_kept`` decides which stay;
    the demo is never added to, and a stored file that can't be opened adds nothing.
    """
    if source_account == demo.ACCOUNT:
        return []
    current = persist.current_reading(sess, trader, source_account)
    if current is None:
        return []
    try:
        record = _texts_of(request, sess, current, reader)
    except (NoSuchFile, CannotDecrypt):
        logger.exception("import %s: a stored file could not be opened to add to", current.id)
        return []
    return [record[at] for at in pl.files_kept([t for _, t in record], text, reader)]


def _charges_for(sess, trader: m.Trader, source_account: str) -> pl.ChargesInput | None:
    """Charges are worked out for a trader's own file, at his own brokerage figure per broker
    where he has declared one. The sample tradebook is not his trading, so it stays as it was:
    gross, and said so."""
    # TICKET-1111, ruled 1 Dec: the sample tradebook stays gross. Its trades are invented, so a
    # charges figure would be about nobody. The reviewer ruled it in Pawan's absence under the
    # 1-2 Dec handoff; Pawan confirms on return.
    # TICKET-1113: every other upload is priced with his per-broker figures.
    return None if source_account == demo.ACCOUNT else persist.charges_input(sess, trader)


def _ingest(
    request: Request,
    sess,
    trader: m.Trader,
    *,
    files: list[tuple[bytes, str]],
    export_date: str | None,
    source_account: str,
    reader: oc.Adapter | None = None,
    recorded: list[m.RawFile] | None = None,
):
    """Store the files, plan them, write them and their Journals: one path for every upload.

    ``reader`` is the trader's confirmed columns, for a broker with no checked reader, and
    ``recorded`` the files he sent, already kept while they waited on his confirmation: they are
    read from the store, and no file is recorded twice.

    Several files dropped together are read as one, with the record's files they
    are read together with, and ``pipeline.combine`` gives a trade two files share once. Each
    is kept as the file he sent; the last is the import's own file, the others are read with it.

    A real upload that rebuilt trades replaces the demo, if he loaded one, before it is
    written (TICKET-842): it is then version 1 of its account with nothing behind it.
    A real file refused outright leaves the demo where it was.
    """
    store = _store(request)
    if recorded is None:
        kept = [(store.put(content), name, pl.text_of(content, reader)) for content, name in files]
        texts = [t for _, _, t in kept]
    else:
        kept = []
        texts = [pl.text_of(store.get(raw.sha256), reader) for raw in recorded]
    dropped_text = pl.combine(texts)
    read_with = _read_with(request, sess, trader, dropped_text, source_account, reader)
    text = dropped_text
    if read_with or len(texts) > 1:
        text = pl.combine([*(t for _, t in read_with), *texts])
    existing = persist.existing_days(sess, trader=trader, source_account=source_account)
    # In production the pipeline refuses a file whose broker map nobody has
    # checked, which is right: a rejection built from a guessed map names an
    # export that may not exist. It refused by raising and nothing caught it,
    # so an upload from an unchecked broker reached the trader as "Internal
    # Server Error" -- the same shape as the consent gate's 500, on the
    # screen that matters most. Dhan is checked now; the second adapter will
    # not be (TD-027), and this is the path it takes.
    try:
        plan = pl.plan_import(
            text,
            context=pl.ImportContext(
                trader_id=str(trader.id),
                source_account=source_account,
                code_version=_code_version(request),
                existing_days=existing,
                export_date=export_date,
                export_date_source="trader" if export_date else None,
                charges=_charges_for(sess, trader, source_account),
                closes=persist.closes_for(sess, pl.closes_needed(text, reader)),
                reader=reader,
            ),
            production=request.app.state.settings.production,
        )
    except filemap.UnverifiedFileMap:
        limits.count_refusal(request, limits.UNVERIFIED_MAP)
        return page(
            request, "upload_closed.html", status_code=503, title="Not open for your broker yet"
        )
    if plan.adapter_id is None:
        _keep_unknown_headers(sess, texts)
    if source_account != demo.ACCOUNT and plan.positions:
        deletion.remove_demo(sess, _store(request), trader=trader)
    if recorded is not None:
        also = (*(raw for raw, _ in read_with), *recorded[:-1])
        imp = persist.write_reading(
            sess,
            trader=trader,
            plan=plan,
            raw=recorded[-1],
            source_account=source_account,
            reads=(*also, recorded[-1]) if also else (),
        )
    else:
        stored, file_name, _ = kept[-1]
        imp = persist.write_plan(
            sess,
            trader=trader,
            plan=plan,
            raw_sha256=stored.sha256,
            original_name=file_name,
            stored_path=str(stored.path),
            size=stored.size,
            source_account=source_account,
            also_reads=(
                *(raw for raw, _ in read_with),
                *(
                    persist.record_file(
                        sess,
                        trader=trader,
                        sha256=one.sha256,
                        original_name=name,
                        stored_path=str(one.path),
                        size=one.size,
                    )
                    for one, name, _ in kept[:-1]
                ),
            ),
        )
    sess.commit()
    logger.info(
        "upload import=%s outcome=%s rows_in=%s rows_parsed=%s rows_excluded=%s",
        imp.id,
        imp.outcome.value,
        imp.rows_in,
        imp.rows_parsed,
        imp.rows_excluded,
    )
    # A record Scope's own lot data cannot size raises here, to the not-ready page, as a
    # quantity that is not whole lots does: never the review, which would say neither.
    written = gen.for_import(sess, trader=trader, lot_gap_raises=True)
    sess.commit()
    day_in.after_import(request.app, sess, trader, written)  # "Your day is in"; never raises
    onward = _onward(sess, trader, imp)
    if request.headers.get("HX-Request") == "true":
        return _read(request, sess, imp, onward)
    return RedirectResponse(onward, status_code=303)


def _onward(sess, trader: m.Trader, imp: m.Import) -> str:
    """Where an upload goes next: home for his first record when it needs nothing from him,
    otherwise the import check, which says what it needs. A later upload keeps its import
    check, which shows what moved."""
    earlier = sess.scalars(
        select(m.Import.id)
        .join(m.Trip, m.Trip.import_id == m.Import.id)
        .where(m.Import.trader_id == trader.id, m.Import.id != imp.id)
        .limit(1)
    ).first()
    if earlier is None and imp.trips_reconstructed > 0 and record_is_clean(sess, imp):
        return "/"
    return f"/imports/{imp.id}"


def _read(request: Request, sess, imp: m.Import, onward: str):
    """Calculating's done state, for an htmx upload (handoff 7, D1 a).

    The final counts, once, and the latest rebuilt trade. A file that rebuilt no
    trade has nothing to show here; htmx is sent straight to its review, which says
    what happened to every row. A clean first record is sent straight home as well:
    the browser posts through htmx, so a read screen here would be the stop before
    home that the plain post already skips - unless the file has days and no times and
    Connect would add them (``_add_times``): then the read screen says so, once.
    """
    add_times = _add_times(sess, imp)
    if onward == "/" and add_times is None:
        return Response(status_code=200, headers={"HX-Redirect": onward})
    latest = sess.scalars(
        select(m.Trip).where(m.Trip.import_id == imp.id).order_by(m.Trip.entry_ts.desc())
    ).first()
    if latest is None:
        return Response(status_code=200, headers={"HX-Redirect": onward})
    raw = sess.get(m.RawFile, imp.raw_file_id)
    return page(
        request,
        "calculating.html",
        title="Your file is read",
        imp=imp,
        file_name=raw.original_name,
        latest=latest,
        onward=onward,
        add_times=add_times,
    )


def _add_times(sess, imp: m.Import) -> SimpleNamespace | None:
    """The read screen's offer to connect, for a file whose trades have a day and no time
    (Dhan's Global Transactions alone): where the broker's Connect is open to him and he isn't
    connected to it. None otherwise."""
    key = brokers.NO_TIMES_FILES.get(imp.adapter_id)
    trader = sess.get(m.Trader, imp.trader_id)
    if key is None or trader is None:
        return None
    href = brokers.connect_page(key, development_data=trader.development_data)
    if not href or bc.live_account(sess, trader, key) is not None:
        return None
    name = brokers.BY_KEY[key].name
    words = brokers.ADD_TIMES_WORDS.format(name=name)
    rest = brokers.ADD_TIMES.format(name=name).removeprefix(words)
    return SimpleNamespace(words=words, href=href, rest=rest)


@router.get("/imports/{import_id}", response_class=HTMLResponse)
def import_review(request: Request, import_id: int):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        imp = _owned_import(sess, trader, import_id)
        if imp is None:
            return page(request, "404.html", status_code=404, title="Not found")

        rows = sess.scalars(
            select(m.ImportRow).where(m.ImportRow.import_id == imp.id).order_by(m.ImportRow.row_no)
        ).all()
        days = sess.scalars(
            select(m.TradingDayVersion)
            .where(m.TradingDayVersion.import_id == imp.id)
            .order_by(m.TradingDayVersion.trading_day)
        ).all()

        groups: dict[str, list[m.ImportRow]] = {}
        for row in rows:
            if row.flag is s.RowFlag.SUSPECTED_DUPLICATE and row.dup_group:
                groups.setdefault(row.dup_group, []).append(row)
        excluded = [r for r in rows if r.status == "EXCLUDED"]
        rejected = [
            SimpleNamespace(row_no=r.row_no, reason=row_words.plain(r.reason))
            for r in rows
            if r.status == "REJECTED"
        ]
        # "Rows set aside" is every row not read as a trade, counted by kind: the rows we
        # could not read, the broker's own lines (a note, a charges line, an offsetting
        # entry: said, so a reader's test that caught a trade would show here rather than
        # vanish), and the repeats of a trade already in the file. Counted in one place for
        # the import check, the "What we could not read" page and its card.
        set_aside = persist.count_set_aside(rows)

        # A first upload has nothing to compare against: every day is new, so the page
        # lists them plainly. Decided here rather than summed in the template (T7).
        first_upload = sum(d.rows_before for d in days) == 0
        changed_days = (
            []
            if first_upload
            else [d.trading_day for d in days if d.diff is not s.DayDiff.IDENTICAL]
        )
        shrunk_days = [d.trading_day for d in days if d.day_shrank]
        read_again = persist.read_with_newer_code(sess, imp)
        earlier = persist.earlier_reading(sess, imp) if read_again else None
        confirmed = [r for r in rows if r.flag is s.RowFlag.TRADER_CONFIRMED_DUPLICATE]
        return page(
            request,
            "import_review.html",
            title="What we read",
            imp=imp,
            groups=groups,
            excluded=excluded,
            set_aside=set_aside,
            rejected=rejected,
            files=persist.files_read(sess, imp),
            days=days,
            first_upload=first_upload,
            changed_days=changed_days,
            shrunk_days=shrunk_days,
            read_again=read_again,
            same_file=persist.reads_same_file_as_before(sess, imp),
            rows_confirmed=len(confirmed) if pl.rebuilt_without_confirmed(imp) else 0,
            trades_before=earlier.trips_reconstructed if earlier else None,
            moved=_what_moved(sess, trader, earlier, imp) if earlier else [],
            held_unsettled=persist.held_unsettled(sess, imp),
            calc=charges_line.of(sess, imp),
            # A broker with no checked reader has no charges reader either: none are guessed.
            charges_offered=(
                charges_open(request)
                and not imp.fees_available
                and imp.trips_reconstructed > 0
                and not cols.is_confirmed(imp.adapter_id)
                # his broker's own charges are in his record already (TICKET-1466)
                and charge_record.own_charges(sess, imp) is None
            ),
        )


WORST_DAYS_ROW = "worst days"
"""The worst-days row's own key. Its label says the count, so the key must not: a record that
goes from four counted days to five is one row that moved."""


def _headline_figures(trips: list[mx.Trip]) -> dict[str, tuple[str, Decimal]]:
    """Each row's key, then its label and figure: each book by its own name, then the worst
    days, labelled with the count the report gives them. No options total beside the books:
    with one option book it repeated that book's figure under a second label."""
    out = {book.label: (book.label, book.net) for book in mx.verdict(trips).books}
    worst = mx.five_worst_days(trips)
    if worst.days:  # none when every position was held past its day
        out[WORST_DAYS_ROW] = (f"Your {formatting.worst_days(len(worst.days))}", worst.sum)
    return out


def _what_moved(sess, trader: m.Trader, before: m.Import, now: m.Import) -> list[dict]:
    """The rupee figures a re-read changed, before and now (TICKET-908).

    The report's own headline figures, each by the function the report uses: the result
    by book (``metrics.verdict``) and the five worst days. Only rows that moved are listed;
    a figure that stayed the same is not news.
    """

    def figures(imp: m.Import) -> dict[str, tuple[str, Decimal]]:
        trips, _ = loader.load_for(sess, trader, imp)
        return _headline_figures(trips)

    was, now_ = figures(before), figures(now)
    keys = list(now_) + [key for key in was if key not in now_]
    rows = []
    for key in keys:
        label, after = now_.get(key, (None, None))
        label_before, before_figure = was.get(key, (None, None))
        if before_figure != after:
            rows.append({"label": label or label_before, "was": before_figure, "now": after})
    return rows


@router.post("/imports/{import_id}/confirm-duplicates")
def confirm_duplicates(
    request: Request, import_id: int, dup_group: str = Form(...), csrf_token: str = Form(None)
):
    """The trader says a flagged group is one trade recorded twice.

    The file is read again as a new version without those rows, so every figure is
    rebuilt from what remains. The earlier version keeps its rows: a confirmation is a
    new reading of the same file, not an edit of what we first read. It adds no file, so
    the day's upload limit doesn't count it. Only the current import's file, as with a
    re-read: an older file's would replace what the report reads. A page left open on an
    earlier reading of this file adds to the current one, so nothing confirmed since is
    lost, and a group already settled writes nothing.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with _READING_AGAIN, make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        imp = _owned_import(sess, trader, import_id)
        current = loader.current_import(sess, trader)
        if imp is None or current is None or not persist.same_file(sess, imp, current):
            return page(request, "404.html", status_code=404, title="Not found")
        if dup_group not in persist.still_suspected(sess, current):
            return RedirectResponse(f"/imports/{current.id}", status_code=303)

        raw = sess.get(m.RawFile, current.raw_file_id)
        assert raw is not None  # import.raw_file_id is a non-null foreign key
        # The same gate the upload path keeps. A confirmation re-reads the file
        # from the store and re-plans it, so an unchecked broker map has to
        # refuse here too -- otherwise the gate held on upload and let go one
        # click later, which is the worse failure of the two (TD-024).
        try:
            plan = _read_stored(request, sess, trader, current, raw, also_confirm=(dup_group,))
        except (NoSuchFile, CannotDecrypt):
            logger.exception("import %s: the stored file could not be opened", current.id)
            return _not_read_again(request, 503, COULD_NOT_OPEN)
        except filemap.UnverifiedFileMap:
            limits.count_refusal(request, limits.UNVERIFIED_MAP)
            return page(
                request, "upload_closed.html", status_code=503, title="Not open for your broker yet"
            )

        new_import = persist.write_reading(
            sess,
            trader=trader,
            plan=plan,
            raw=raw,
            reads=persist.files_read(sess, current),
            source_account=current.source_account,
        )
        gen.for_import(sess, trader=trader)
        sess.commit()
        return RedirectResponse(f"/imports/{new_import.id}", status_code=303)


@router.post("/imports/{import_id}/read-again")
def read_again(request: Request, import_id: int, csrf_token: str = Form(None)):
    """He asks for his stored file to be read by the current code (TICKET-844).

    A new version of the import reading the same ``RawFile``, so nothing earlier changes
    and the day's upload limit doesn't count it. Only the current import's file: any older
    or refused one would replace what the report reads. When there's nothing to do it
    writes nothing, so repeat clicks are harmless. Everything, Journals included, commits
    together or not at all, so a failure leaves the old import current.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    # One process (ADR 007), so this makes the check and the write one step: the second
    # of a double click waits, then finds the import already current.
    with _READING_AGAIN, make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        imp = _owned_import(sess, trader, import_id)
        current = loader.current_import(sess, trader)
        if imp is None or current is None or not persist.same_file(sess, imp, current):
            return page(request, "404.html", status_code=404, title="Not found")
        if not pl.read_again_due(sess, current):
            return RedirectResponse(f"/imports/{current.id}", status_code=303)
        return read_current_again(request, sess, trader, current)


def read_current_again(request: Request, sess, trader: m.Trader, current: m.Import):
    """A new reading of his current import's stored file, written with its Journals in one
    commit. Everything read_again does once it has decided a re-read is due; the brokerage
    form calls it too, because a new figure is a reason to read again."""
    raw = sess.get(m.RawFile, current.raw_file_id)
    try:
        plan = _read_stored(request, sess, trader, current, raw)
    except (NoSuchFile, CannotDecrypt):
        logger.exception("import %s: the stored file could not be opened", current.id)
        return _not_read_again(request, 503, COULD_NOT_OPEN)
    except filemap.UnverifiedFileMap:
        limits.count_refusal(request, limits.UNVERIFIED_MAP)
        return page(
            request, "upload_closed.html", status_code=503, title="Not open for your broker yet"
        )
    except Exception:  # an unforeseen failure must still leave his record as it was
        logger.exception("import %s: the stored file could not be planned", current.id)
        return _not_read_again(request, 422, COULD_NOT_READ)
    if plan.outcome is s.ImportOutcome.REJECTED or not plan.trips:
        return _not_read_again(request, 422, COULD_NOT_READ)

    try:
        new_import = persist.write_reading(
            sess,
            trader=trader,
            plan=plan,
            raw=raw,
            reads=persist.files_read(sess, current),
            source_account=current.source_account,
        )
        gen.for_import(sess, trader=trader)
        sess.commit()
    except Exception:  # as above: nothing has been committed
        sess.rollback()
        logger.exception("import %s: the new reading could not be written", current.id)
        return _not_read_again(request, 422, COULD_NOT_READ)
    return RedirectResponse(f"/imports/{new_import.id}", status_code=303)


def _not_read_again(request: Request, status_code: int, sentence: str):
    return page(
        request,
        "read_again_failed.html",
        status_code=status_code,
        title="Your file was not read again",
        sentence=sentence,
    )


def _read_stored(
    request: Request,
    sess,
    trader: m.Trader,
    imp: m.Import,
    raw: m.RawFile,
    also_confirm: tuple[str, ...] = (),
) -> pl.ImportPlan:
    """A new plan of an import's stored files, keeping what was stated and confirmed on it.

    Every file the reading read, together, as when they were uploaded (TICKET-926). A reading
    made from his confirmed columns is read from them again, unless a checked reader now takes
    the file, which then reads it (``pipeline.reader_of``).
    """
    reader = cols.reader_of(sess, imp) if cols.is_confirmed(imp.adapter_id) else None
    text = pl.combine([t for _, t in _texts_of(request, sess, imp, reader)])
    return pl.plan_import(
        text,
        context=pl.ImportContext(
            trader_id=str(trader.id),
            source_account=imp.source_account,
            code_version=_code_version(request),
            existing_days=persist.existing_days(
                sess, trader=trader, source_account=imp.source_account
            ),
            export_date=imp.export_date,
            export_date_source=imp.export_date_source,
            charges=_charges_for(sess, trader, imp.source_account),
            closes=persist.closes_for(sess, pl.closes_needed(text, reader)),
            reader=reader,
        ),
        production=request.app.state.settings.production,
        confirmed_groups=persist.confirmed_groups(sess, imp) | set(also_confirm),
    )
