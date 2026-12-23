"""day_in_email: the opt-in "Your day is in" email, its switch and the days it was sent for

Three columns on ``trader``, the switch and its consent record (TICKET-1406, rikk's ruling: a
per-switch record, no new consent version): ``day_in_email_on``, off for every trader, new and
existing (server default false); ``day_in_email_wording``, the version of the words he saw when he
turned it on; ``day_in_email_on_at``, when. Nothing is sent without the last two.

A new table, ``day_in_email_sent``: one row per day an email went out for, so a day is never
mailed twice and no trader gets more than one a day. His own record: account deletion removes it
with him.

The timestamp columns are written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028
and 0048 use: no application import (R2, 1153).

Revision ID: 0052
Revises: 0051
"""

import sqlalchemy as sa
from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN, not a batch: a batch rebuilds ``trader``, which every other table points
    # at, and SQLite refuses to drop it while its rows are referenced.
    op.add_column(
        "trader",
        sa.Column("day_in_email_on", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("trader", sa.Column("day_in_email_wording", sa.String(32), nullable=True))
    op.add_column("trader", sa.Column("day_in_email_on_at", sa.DateTime(), nullable=True))
    op.create_table(
        "day_in_email_sent",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("trading_day", sa.String(10), nullable=False),
        sa.Column("journal_id", sa.Integer(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("trader_id", "trading_day", name="uq_day_in_email_sent_day"),
    )


def downgrade() -> None:
    op.drop_table("day_in_email_sent")
    op.drop_column("trader", "day_in_email_on_at")
    op.drop_column("trader", "day_in_email_wording")
    op.drop_column("trader", "day_in_email_on")
