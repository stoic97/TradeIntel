"""How many tradebooks have been read, for the one public line "{N} tradebooks read so far".

A tradebook read is a file someone uploaded that an accepted reading read: a distinct raw
file. By rikk's rule of 19 Dec 2026 ("let it count every time we upload, so we will know how
many times we are doing it"), every account counts, the team's development, admin and test
accounts included. Left out are only:

- rejected files (nothing was read from them);
- the files a broker connection writes for itself on a visit, named "<broker>-connection.csv":
  a day fetched is not an upload;
- files the code puts in by itself, not uploads: the sample's invented trader
  (``SAMPLE_LOGIN``) and the demo file a new account can start from (``demo.ACCOUNT``);
- a deleted trader's files, which are gone with him (accounts/deletion.py).

A file read again with newer code, or read together with others (a Groww trader's stocks and
F&O files), counts once per file. The number is shown as it is, from 1; at 0 there is no line.
It is worked out at most once an hour, so a refresh never moves it.

Beside it, for plusev.in's line "{N} tradebooks · {M} trades read so far", the trades read
(``trades_read``): each trade counted once. Every reading of a trader's upload holds his earlier
files too, with duplicates removed, so his current record (his latest reading that has trades,
the one his report reads: ``mirror.loader.current_import``) already counts each of his trades
once. The sum of those, over traders, is the count. Left out as above: the sample's invented
trader, and a trader whose current record is the demo.
"""

from __future__ import annotations

import json
import threading
import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.production import demo
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s

KEEP_SECONDS = 60 * 60
"""How long a worked-out count is kept before it is worked out again."""

FETCHED_SUFFIX = "-connection.csv"
"""The name every broker connection gives the file it writes on a visit (broker_fetch.FILE_NAME
and its siblings): those are fetched days, not uploads."""

SAMPLE_LOGIN = "scope-sample"
"""The sample's invented trader (routes_identity.SAMPLE_LOGIN_ID): its file is put in by the
code, not uploaded. Pinned equal to the live name by a test."""

_lock = threading.Lock()
_kept: dict[int, tuple[float, int, int]] = {}


def _now() -> float:
    return time.monotonic()


def forget() -> None:
    """Drop every kept count (tests, and nothing else)."""
    with _lock:
        _kept.clear()


def tradebooks_read(sess: Session) -> int:
    """The distinct uploaded files that an accepted reading read, on any account."""
    rows = sess.execute(
        select(m.Import.raw_file_id, m.Import.reads_files)
        .join(m.Trader, m.Trader.id == m.Import.trader_id)
        .where(
            m.Import.outcome != s.ImportOutcome.REJECTED,
            m.Import.source_account != demo.ACCOUNT,
            m.Trader.login_id != SAMPLE_LOGIN,
        )
    ).all()
    file_ids: set[int] = set()
    for raw_file_id, reads_files in rows:
        file_ids.update(json.loads(reads_files) if reads_files else [raw_file_id])
    if not file_ids:
        return 0
    return len(
        set(
            sess.scalars(
                select(m.RawFile.id).where(
                    m.RawFile.id.in_(file_ids),
                    ~m.RawFile.original_name.endswith(FETCHED_SUFFIX),
                )
            )
        )
    )


def trades_read(sess: Session) -> int:
    """The trades in every trader's current record, each counted once; the sample and demo out."""
    current = (
        select(m.Import.trader_id, func.max(m.Import.id).label("import_id"))
        .join(m.Trip, m.Trip.import_id == m.Import.id)
        .group_by(m.Import.trader_id)
        .subquery()
    )
    return (
        sess.scalar(
            select(func.count(m.Trip.id))
            .join(current, current.c.import_id == m.Trip.import_id)
            .join(m.Import, m.Import.id == m.Trip.import_id)
            .join(m.Trader, m.Trader.id == m.Import.trader_id)
            .where(m.Import.source_account != demo.ACCOUNT, m.Trader.login_id != SAMPLE_LOGIN)
        )
        or 0
    )


def shown(n: int) -> int | None:
    """What the page says: the number as it is, or nothing at 0."""
    return n if n > 0 else None


def both(engine) -> tuple[int, int]:
    """The tradebooks and the trades read, worked out at most once every ``KEEP_SECONDS`` for
    this database, together, so the two never come from different hours."""
    key = id(engine)
    now = _now()
    with _lock:
        kept = _kept.get(key)
        if kept is not None and now - kept[0] < KEEP_SECONDS:
            return kept[1], kept[2]
    with make_session(engine) as sess:
        tradebooks, trades = tradebooks_read(sess), trades_read(sess)
    with _lock:
        _kept[key] = (now, tradebooks, trades)
    return tradebooks, trades


def cached(engine) -> int:
    """The tradebook count, as ``both`` keeps it."""
    return both(engine)[0]


def for_request(request) -> int | None:
    """The number a page shows, or None when it shows no line."""
    return shown(cached(request.app.state.engine))
