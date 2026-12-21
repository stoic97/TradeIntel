"""hero_feedback: asked once per screen per upload, and a change kept with its time

"Does this match your trading?" on a hero screen was kept once per trader and screen (0043). Each
upload is a new reading, so the answer now belongs to the upload: the unique key becomes
(trader_id, screen, import_id). "Change" lets him change the latest answer on an upload; the row
is never updated, so each change is its own row in a new table, hero_feedback_change, with its
time, and the latest stands.

SQLite cannot change a unique key in place, so hero_feedback is rebuilt: a new table with the new
key, every row copied with its id, the old one dropped and the new one renamed. Foreign keys are
on while this runs, and dropping a table another one points at would empty that one too, so the
reasons (hero_feedback_reason, which points at hero_feedback) are set aside in a plain table
first and put back after. No row is lost.

Downgrade keeps each screen's first answer, as 0043 held it, with its reason; the answers on later
uploads and the changes go, since 0043's key cannot hold them.

The timestamp columns are written as sa.DateTime(), the frozen snapshot of AwareDateTime that
0028 uses: no application import (R2, 1153).

0042 is main's head; 0044 to 0046 are taken by open pull requests. This one follows main's head;
whichever lands later re-points its ``down_revision``.

Revision ID: 0047
Revises: 0042
"""

import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0042"
branch_labels = None
depends_on = None

NEW = "_hero_feedback_rebuilt"
KEPT = "_hero_feedback_reason_kept"
COLUMNS = "id, trader_id, screen, answer, import_id, answered_at"
REASON_COLUMNS = "id, feedback_id, reason, given_at"


def _feedback_table(name: str, unique: tuple[str, ...]) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trader_id", sa.Integer(), nullable=False),
        sa.Column("screen", sa.String(length=32), nullable=False),
        sa.Column("answer", sa.String(length=16), nullable=False),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("answered_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["import_id"], ["import.id"]),
        sa.ForeignKeyConstraint(["trader_id"], ["trader.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(*unique),
    )


def _reason_table() -> None:
    op.create_table(
        "hero_feedback_reason",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("feedback_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("given_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["feedback_id"], ["hero_feedback.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("feedback_id"),
    )


def _rebuild(unique: tuple[str, ...], keep_where: str = "") -> None:
    """hero_feedback again under `unique`, its rows (those `keep_where` keeps) and their reasons
    copied with their ids."""
    op.create_table(
        KEPT,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("feedback_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("given_at", sa.DateTime(), nullable=False),
    )
    op.execute(
        f"INSERT INTO {KEPT} ({REASON_COLUMNS}) SELECT {REASON_COLUMNS} FROM hero_feedback_reason"
    )
    op.drop_table("hero_feedback_reason")
    _feedback_table(NEW, unique)
    op.execute(
        f"INSERT INTO {NEW} ({COLUMNS}) SELECT {COLUMNS} FROM hero_feedback {keep_where}".strip()
    )
    op.drop_index("ix_hero_feedback_import_id", table_name="hero_feedback")
    op.drop_table("hero_feedback")
    op.rename_table(NEW, "hero_feedback")
    op.create_index("ix_hero_feedback_import_id", "hero_feedback", ["import_id"])
    _reason_table()
    op.execute(
        f"INSERT INTO hero_feedback_reason ({REASON_COLUMNS}) SELECT {REASON_COLUMNS} FROM {KEPT} "
        "WHERE feedback_id IN (SELECT id FROM hero_feedback)"
    )
    op.drop_table(KEPT)


def upgrade() -> None:
    _rebuild(("trader_id", "screen", "import_id"))
    op.create_table(
        "hero_feedback_change",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("feedback_id", sa.Integer(), nullable=False),
        sa.Column("answer", sa.String(length=16), nullable=False),
        sa.Column("changed_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["feedback_id"], ["hero_feedback.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_hero_feedback_change_feedback_id", "hero_feedback_change", ["feedback_id"])


def downgrade() -> None:
    op.drop_index("ix_hero_feedback_change_feedback_id", table_name="hero_feedback_change")
    op.drop_table("hero_feedback_change")
    _rebuild(
        ("trader_id", "screen"),
        "WHERE id IN (SELECT MIN(id) FROM hero_feedback GROUP BY trader_id, screen)",
    )
