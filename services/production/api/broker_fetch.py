"""Opening Scope with a kept Dhan key: fetch his trades since the last fetch, as an upload would.

``on_visit`` is what the signed-in home page calls first. With no kept key it does nothing and
calls nobody. With one, it runs ``broker_connection.fetch_on_open``, which hands the key and the
time of the last fetch to ``_fetch`` below and moves that time on only once the fetch returns.

The fetch reads his trades from Dhan (``dhan_client``, read-only) from the day of the last fetch
to today, writes them in the shape of Dhan's own tradebook export (``dhan_trades``) together with
the earlier days of his record, and sends that through the upload's own pipeline: plan, write,
Journals. So fetched trades and the same trades uploaded give the same record, and a day fetched
again is a new version of that day, never a second copy of its trades.

Three answers come back to the page:

- nothing to say (no key, a fetch that worked, a fetch too soon after the last, Dhan being
  unreachable, or a record the fetch can't carry whole; the last two leave the since-point
  where it was and the page opening as usual);
- ``RECONNECT``, when Dhan's key has expired or Dhan rejects it (DH-901): Scope's copy is
  deleted first, and the page asks him to connect again.

One fetch runs at a time for his connection (``broker_connection.claim_fetch``): a visit or a
"Fetch now" while one runs does not call Dhan. "Fetch now" (``fetch_now``, Sync now on the
accounts list) runs the same fetch once ``SYNC_COOLDOWN`` has passed since the last one, and
answers in a word what happened. A run that does not finish is kept by its kind
(``broker_connection.note_sync_failed``), so the accounts list can say why.

**A fetch never shrinks his record.** The record it writes is the earlier days plus the fetch,
so it needs every file his record was read from. Dhan's trade-level file, its Global
Transactions file, or both joined are carried (``dhan_trades.joins``). If one of them can't be
opened, or is in no Dhan shape (a file from another broker), the fetch stops before it calls
Dhan: nothing is written, the since-point stays, the page opens as usual, and the log says why by
its kind.

``sync`` is the run the step-3 Syncing page starts after a connect (``connect_sync``): the same
run with no wait, which also says each part as it finishes (the key opened, his trades pulled,
the fills paired into trades, the review built), and how many trades have come after each page
of Dhan's history, so the page can tick its checklist.

**How long Dhan may take.** A visit and Sync now wait on Dhan while he waits on the page, so they
give the whole history ``VISIT_BUDGET_SECONDS``: enough for a top-up from the last day held. The
Syncing page's run is a background job nobody waits on, and a first sync brings a year: it has
``FIRST_SYNC_BUDGET_SECONDS``, minutes, never a visit's seconds (Dhan sends 20 fills a page at
0.3 to 1.3 s a page, so a year of an active account takes tens of seconds). Running out of either
is kept as its own kind (``out_of_time``), never as Dhan not answering; the history is never
shortened to fit.

Nothing here logs or shows the key. A failure is logged by its kind only, never its text.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.accounts import broker_connection as bc
from services.production.accounts import dhan_client as dc
from services.production.accounts import dhan_trades as dt
from services.production.accounts.file_store import CannotDecrypt, FileStore, NoSuchFile
from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.journal import generate as gen
from services.production.notify import day_in

logger = logging.getLogger(__name__)

BROKER = "dhan"
SOURCE_ACCOUNT = "A"
"""The account an upload writes to: a fetch adds to the same record."""
RECONNECT = "/connect/dhan?again=1"
FETCH_GAP = timedelta(minutes=15)
"""A visit within this long of the last fetch does not call Dhan again: home opens often."""
SYNC_COOLDOWN = timedelta(minutes=5)
"""A Sync now within this long of the last fetch does not call the broker again; the accounts
list says when he can sync again. Only the tap waits this long: a visit keeps ``FETCH_GAP``."""
FIRST_LOOKBACK_DAYS = 365
"""With no record, the first fetch reaches back a year. Dhan's docs give no limit on the range;
how far back it really answers is to be measured on a consenting live account."""
VISIT_BUDGET_SECONDS = 10.0
"""The most a visit (or Sync now) waits on Dhan in all, across every page: home opens after the
fetch. A top-up from the last day held is a page or two."""
FIRST_SYNC_BUDGET_SECONDS = 8 * 60.0
"""The most the Syncing page's background run waits on Dhan in all. Minutes, so a year of an
active account comes whole; under ``broker_connection.FETCH_RUN_STALE`` (10 minutes), so the run's
claim on his connection never goes stale while it is still pulling."""
IST = ZoneInfo("Asia/Kolkata")
FILE_NAME = "dhan-connection.csv"

Progress = Callable[[str], None]
"""Told each part of a run as it finishes: one of ``PARTS``, in that order."""
OPENED, PULLED, PAIRED, BUILT = "opened", "pulled", "paired", "built"
PARTS = (OPENED, PULLED, PAIRED, BUILT)
_PULLING = "pulling:"


def pulling(n: int) -> str:
    """What ``Progress`` is told after each page of the history: ``n`` trades have come so far.
    Not a part: the part ``PULLED`` is told once the last page is in."""
    return f"{_PULLING}{n}"


def so_far(said: str) -> int | None:
    """How many trades ``said`` reports have come so far, when it is ``pulling``'s word."""
    if not said.startswith(_PULLING):
        return None
    try:
        return int(said[len(_PULLING) :])
    except ValueError:
        return None


def _quiet(part: str) -> None:
    """A run nobody watches part by part: a visit, or Fetch now."""


class _TooSoon(Exception):
    """The last fetch was within ``FETCH_GAP``: nothing is fetched and the since-point stays."""


class _RecordNotCarried(Exception):
    """An earlier file of his record can't be opened, or is not in Dhan's tradebook shape.

    A record written without it would be shorter than the one he has, so nothing is fetched or
    written and the since-point stays. The message is the reason's kind, never a file's text.
    """


def _today() -> date:
    return datetime.now(IST).date()


def _store(request: Request) -> FileStore:
    settings = request.app.state.settings
    return FileStore(root=settings.file_store, key=settings.file_key)


def _earlier_texts(
    request: Request,
    sess: Session,
    trader: m.Trader,
    *,
    carries: Callable[[str], bool] = dt.carries,
    shape: str = "Dhan's tradebook",
) -> list[str]:
    """The files his current record was read from, oldest first; none when he has no record.

    ``carries`` says whether a file is in the shape the fetching broker's record is written in
    (Dhan's tradebook by default; a Zerodha fetch passes Console's). Raises ``_RecordNotCarried``
    when one can't be opened or is in another shape.
    """
    current = persist.current_reading(sess, trader, SOURCE_ACCOUNT)
    if current is None:
        return []
    try:
        raws = persist.files_read(sess, current)
    except persist.FileRowMissing:
        raise _RecordNotCarried("an earlier file's row is missing") from None
    try:
        texts = [pl.text_of(_store(request).get(raw.sha256)) for raw in raws]
    except (NoSuchFile, CannotDecrypt) as unopened:
        raise _RecordNotCarried(type(unopened).__name__) from None
    if not all(carries(text) for text in texts):
        raise _RecordNotCarried(f"an earlier file is not in {shape} shape")
    return texts


def _first_day(earlier: list[str]) -> date:
    """With no fetch yet: the first day his files hold when one is a Global Transactions file
    (its days come again with times), else the last day already in his record (fetched again
    whole), else a year."""
    held = dt.first_day_held(earlier)
    if held is not None:
        return held
    days = [
        line[:10]
        for text in earlier
        for line in text.splitlines()[1:]
        if len(line) >= 10 and line[4] == "-" and line[7] == "-"
    ]
    if days:
        try:
            return date.fromisoformat(max(days))
        except ValueError:
            pass
    return _today() - timedelta(days=FIRST_LOOKBACK_DAYS)


def _ingest(
    request: Request,
    sess: Session,
    trader: m.Trader,
    content: bytes,
    progress: Progress = _quiet,
    file_name: str = FILE_NAME,
) -> None:
    """The upload's own path (routes_upload._ingest): store, plan, write, Journals.

    It differs from an upload in one way: the file is his whole record already (the earlier days
    and the fetch), so it is not read together with the earlier files again.
    """
    stored = _store(request).put(content)
    plan = pl.plan_import(
        pl.text_of(content),
        context=pl.ImportContext(
            trader_id=str(trader.id),
            source_account=SOURCE_ACCOUNT,
            code_version=request.app.state.code_version,
            existing_days=persist.existing_days(sess, trader=trader, source_account=SOURCE_ACCOUNT),
            export_date=_today().isoformat(),
            export_date_source="connection",
            charges=persist.charges_input(sess, trader),
        ),
        production=request.app.state.settings.production,
    )
    imp = persist.write_plan(
        sess,
        trader=trader,
        plan=plan,
        raw_sha256=stored.sha256,
        original_name=file_name,
        stored_path=str(stored.path),
        size=stored.size,
        source_account=SOURCE_ACCOUNT,
        also_reads=(),
    )
    sess.commit()
    progress(PAIRED)
    logger.info(
        "connection import=%s outcome=%s rows_in=%s rows_parsed=%s",
        imp.id,
        imp.outcome.value,
        imp.rows_in,
        imp.rows_parsed,
    )
    written = gen.for_import(sess, trader=trader)
    sess.commit()
    day_in.after_import(request.app, sess, trader, written)  # "Your day is in"; never raises
    progress(BUILT)


def _fetcher(
    request: Request,
    sess: Session,
    trader: m.Trader,
    now: datetime,
    gap: timedelta = FETCH_GAP,
    told: dict | None = None,
    progress: Progress = _quiet,
    budget: float = VISIT_BUDGET_SECONDS,
):
    def fetch(key: str, since: datetime | None) -> None:
        if since is not None and now - since < gap:
            raise _TooSoon
        progress(OPENED)
        earlier = _earlier_texts(request, sess, trader, carries=dt.joins)
        start = since.astimezone(IST).date() if since is not None else _first_day(earlier)
        client = dc.DhanClient(key, transport=getattr(request.app.state, "dhan_transport", None))
        trades = client.trades(
            start, _today(), budget=budget, on_page=lambda n: progress(pulling(n))
        )
        came = _what_came(trades)
        if told is not None:
            told["fetched"] = came
        if came[1] is not None:
            bc.note_fetched_from(sess, trader, BROKER, came[1])
        progress(PULLED)
        fetched = dt.to_tradebook(trades)
        content = dt.record_text(earlier, fetched, from_day=start).encode()
        if len(content.splitlines()) < 2:
            return  # no trades in his record at all yet: nothing to read
        digest = hashlib.sha256(content).hexdigest()
        already = sess.scalars(
            select(m.RawFile.id).where(m.RawFile.trader_id == trader.id, m.RawFile.sha256 == digest)
        ).first()
        if already is None:
            _ingest(request, sess, trader, content, progress)

    return fetch


def _forget_key(sess: Session, trader: m.Trader) -> None:
    bc.lapse(sess, trader, BROKER)


def _what_came(trades: list[dict]) -> tuple[int, str | None, str | None]:
    """How many trades a fetch brought, and the first and last day they fall on (IST dates)."""
    days = sorted(
        str(t.get("exchangeTime") or t.get("createTime") or "")[:10]
        for t in trades
        if str(t.get("exchangeTime") or t.get("createTime") or "")[:10]
    )
    return len(trades), (days[0] if days else None), (days[-1] if days else None)


# What a run comes to, in a word: what "Fetch now" says, and what a visit does next.
NONE, DONE, BUSY, AGAIN, FAILED, SOON = "none", "done", "busy", "again", "failed", "soon"


def _failed(sess: Session, trader: m.Trader, broker: str, kind: str, at: datetime) -> None:
    """Keep that this run did not finish, by its kind, after the run's own rollback."""
    bc.note_sync_failed(sess, trader, broker, kind, at)
    sess.commit()


def _run(
    request: Request,
    sess: Session,
    trader: m.Trader,
    *,
    gap: timedelta = FETCH_GAP,
    told: dict | None = None,
    progress: Progress = _quiet,
    budget: float = VISIT_BUDGET_SECONDS,
) -> str:
    if not bc.kept(sess, trader, BROKER):
        return NONE
    now = datetime.now(UTC)
    if not bc.claim_fetch(sess, trader, BROKER, now):
        return BUSY
    file_key = request.app.state.settings.file_key
    try:
        visit = bc.fetch_on_open(
            sess,
            trader,
            BROKER,
            file_key,
            _fetcher(
                request, sess, trader, now, gap=gap, told=told, progress=progress, budget=budget
            ),
            now=now,
        )
    except _TooSoon:
        sess.rollback()
        return SOON
    except _RecordNotCarried as why:
        sess.rollback()
        logger.warning(
            "trader %s: the Dhan fetch stopped before writing; his record is kept as it was (%s)",
            trader.id,
            why,
        )
        _failed(sess, trader, BROKER, "not_carried", now)
        return FAILED
    except dc.TokenRejected:
        sess.rollback()
        _forget_key(sess, trader)
        sess.commit()
        return AGAIN
    except dc.OutOfTime:
        # Dhan was answering; the time this run had for his history ran out. Not "didn't answer".
        sess.rollback()
        logger.warning("trader %s: the Dhan fetch ran out of time before its last page", trader.id)
        _failed(sess, trader, BROKER, "out_of_time", now)
        return FAILED
    except Exception as failed:  # noqa: BLE001 - a fetch that fails never stops the page opening
        sess.rollback()
        logger.warning(
            "trader %s: the Dhan fetch did not finish (%s)", trader.id, type(failed).__name__
        )
        _failed(sess, trader, BROKER, "no_answer", now)
        return FAILED
    finally:
        bc.release_fetch(sess, trader, BROKER)
    sess.commit()
    if visit is not None and visit.reconnect:
        return AGAIN
    return DONE


def on_visit(
    request: Request, sess: Session, trader: m.Trader, told: dict | None = None
) -> str | None:
    """Fetch on opening Scope. Returns where to send him (to connect again), or None.

    ``told``, when given, is filled with what this fetch brought (``fetched``: the count and the
    first and last day), so the page after a connect can say it."""
    return RECONNECT if _run(request, sess, trader, told=told) == AGAIN else None


def fetch_now(request: Request, sess: Session, trader: m.Trader) -> str:
    """ "Fetch now" (Sync now): the same fetch as opening Scope, once ``SYNC_COOLDOWN`` has passed
    since the last one. Returns one of NONE, DONE, BUSY, AGAIN, FAILED or SOON."""
    return _run(request, sess, trader, gap=SYNC_COOLDOWN)


Came = tuple[int, str | None, str | None]
"""What a fetch brought: how many trades, and the first and last day they fall on."""


def sync(
    request: Request, sess: Session, trader: m.Trader, progress: Progress
) -> tuple[str, Came | None]:
    """The Syncing page's run (``connect_sync``): Fetch now's run, told part by part, as a
    background job with ``FIRST_SYNC_BUDGET_SECONDS`` for the history, not a visit's. Returns
    the run's word and what Dhan sent (None when the run never reached Dhan)."""
    told: dict = {}
    outcome = _run(
        request,
        sess,
        trader,
        gap=timedelta(0),
        told=told,
        progress=progress,
        budget=FIRST_SYNC_BUDGET_SECONDS,
    )
    return outcome, told.get("fetched")
