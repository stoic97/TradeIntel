"""hero_feedback: "Does this match your trading?" on each hero screen, kept against its key

A hero screen asks the question a chapter asks (B4), once per screen per trader, and the answer
is kept against the screen's key (scope_map.HEROES). Two new tables, shaped like chapter_feedback
and chapter_feedback_reason (0002), with the screen's key where those hold a chapter number, and
the index on import_id that 0030 gives every foreign key no unique constraint leads. No existing
row or column changes.

The timestamp columns are written as sa.DateTime(), the frozen snapshot of AwareDateTime that
0028 uses: no application import (R2, 1153).

0039 is main's head; 0040 to 0042 are taken by open pull requests. This one follows main's head;
whichever lands later re-points its ``down_revision``.

Revision ID: 0043
Revises: 0039
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hero_feedback",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trader_id", sa.Integer(), nullable=False),
        sa.Column("screen", sa.String(length=32), nullable=False),
        sa.Column("answer", sa.String(length=16), nullable=False),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("answered_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["import_id"], ["import.id"]),
        sa.ForeignKeyConstraint(["trader_id"], ["trader.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trader_id", "screen"),
    )
    op.create_index("ix_hero_feedback_import_id", "hero_feedback", ["import_id"])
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


def downgrade() -> None:
    op.drop_table("hero_feedback_reason")
    op.drop_index("ix_hero_feedback_import_id", table_name="hero_feedback")
    op.drop_table("hero_feedback")
