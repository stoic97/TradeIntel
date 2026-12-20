"""hero feedback (TICKET-1238): one answer per hero screen per trader, and its optional reason

The chapter's question, asked on each hero screen and kept against the screen's key. Two new
tables, nothing else changes. 0039 is main's head.

Revision ID: 0040
Revises: 0039
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import services.production.db.types as dbtypes

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hero_feedback",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trader_id", sa.Integer(), nullable=False),
        sa.Column("hero", sa.String(length=32), nullable=False),
        sa.Column("answer", sa.String(length=16), nullable=False),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("answered_at", dbtypes.AwareDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["import_id"], ["import.id"]),
        sa.ForeignKeyConstraint(["trader_id"], ["trader.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trader_id", "hero"),
    )
    op.create_index("ix_hero_feedback_import_id", "hero_feedback", ["import_id"])
    op.create_table(
        "hero_feedback_reason",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("feedback_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("given_at", dbtypes.AwareDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["feedback_id"], ["hero_feedback.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("feedback_id"),
    )


def downgrade() -> None:
    op.drop_index("ix_hero_feedback_import_id", table_name="hero_feedback")
    op.drop_table("hero_feedback_reason")
    op.drop_table("hero_feedback")
