"""challenge: the exchange and sessions it was started on

A challenge counts the trading days of the exchange most of his trades are on, in the sessions he
trades there. That used to be worked out again each time a page was drawn, so a later upload with
another majority moved the days of a challenge already running. The challenge now holds both,
written when it starts.

A challenge that already exists is filled here, once, by the rule as it stood at 0023 and over each
trader's current file (the newest upload that has any trades): the exchange most of his trades are
on, a tie to the name first in the alphabet, NSE when there is none, and the sessions he traded on
that exchange. The columns are then required, so nothing is left to fill on a later read.

Revision ID: 0024
Revises: 0023
"""

from collections import Counter
from datetime import UTC, time
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

# ---- snapshot of closures.main_exchange as of 0023's head; intentionally frozen ----
# A migration must mean the same thing whenever it is replayed, so the rule is written out here
# and imports nothing from the application. If the live rule changes, this one does not.
_SESSIONS = {"NSE": ("day",), "BSE": ("day",), "MCX": ("morning", "evening")}
_EVENING_FROM = time(17, 0)  # MCX's evening session opens at 17:00 India time
_IST = ZoneInfo("Asia/Kolkata")
_FALLBACK = "NSE"


def _session_of(exchange, entry):
    if exchange != "MCX":
        return "day"
    return "evening" if entry.astimezone(_IST).time() >= _EVENING_FROM else "morning"


def _main_exchange(trades):
    """(exchange, sessions) from (exchange, entry time) per trade."""
    counts = Counter(x for x, _at in trades if x in _SESSIONS)
    if not counts:
        return _FALLBACK, frozenset(_SESSIONS[_FALLBACK])
    exchange = min(counts, key=lambda x: (-counts[x], x))
    sessions = frozenset(_session_of(x, at) for x, at in trades if x == exchange and at is not None)
    return exchange, sessions or frozenset(_SESSIONS[exchange])


# ---- end of the snapshot ----


def upgrade() -> None:
    # NOT NULL from the start, with NSE's whole day as the stand-in until the backfill below has
    # run; SQLite cannot add a required column without one, and rebuilding the table afterwards to
    # drop it would reorder its constraints from one run to the next.
    op.add_column(
        "challenge",
        sa.Column("main_exchange", sa.String(length=16), nullable=False, server_default=_FALLBACK),
    )
    op.add_column(
        "challenge",
        sa.Column(
            "main_sessions",
            sa.String(length=32),
            nullable=False,
            server_default=",".join(_SESSIONS[_FALLBACK]),
        ),
    )

    bind = op.get_bind()
    challenge = sa.table(
        "challenge",
        sa.column("id"),
        sa.column("trader_id"),
        sa.column("main_exchange"),
        sa.column("main_sessions"),
    )
    imp = sa.table("import", sa.column("id"), sa.column("trader_id"))
    trip = sa.table(
        "trip", sa.column("import_id"), sa.column("exchange"), sa.column("entry_ts", sa.DateTime())
    )
    for challenge_id, trader_id in bind.execute(
        sa.select(challenge.c.id, challenge.c.trader_id)
    ).all():
        current = bind.execute(
            sa.select(sa.func.max(imp.c.id))
            .select_from(imp.join(trip, trip.c.import_id == imp.c.id))
            .where(imp.c.trader_id == trader_id)
        ).scalar()
        rows = (
            []
            if current is None
            else bind.execute(
                sa.select(trip.c.exchange, trip.c.entry_ts).where(trip.c.import_id == current)
            ).all()
        )
        # A stored time is UTC; a driver that hands it back without a zone still means UTC.
        trades = [(x, at if at is None or at.tzinfo else at.replace(tzinfo=UTC)) for x, at in rows]
        exchange, sessions = _main_exchange(trades)
        bind.execute(
            sa.update(challenge)
            .where(challenge.c.id == challenge_id)
            .values(main_exchange=exchange, main_sessions=",".join(sorted(sessions)))
        )


def downgrade() -> None:
    with op.batch_alter_table("challenge") as batch:
        batch.drop_column("main_sessions")
        batch.drop_column("main_exchange")
