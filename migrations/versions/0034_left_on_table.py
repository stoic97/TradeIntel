"""bar_trade_figure.left_on_table and left_reason: Left on table, stored by the bar-figure job

The founder's definition (signed 18 Dec 2026, docs/product/definitions_v1.md section 11): for a
trade with its instrument's own minute bars, how far the price went his way after he exited, to
that session's close, in rupees before charges. A trade with no bars of its own has no figure and
its reason. Both start empty; the job fills them when it next works an import out.

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bar_trade_figure") as batch:
        batch.add_column(sa.Column("left_on_table", sa.String(32), nullable=True))
        batch.add_column(sa.Column("left_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bar_trade_figure") as batch:
        batch.drop_column("left_reason")
        batch.drop_column("left_on_table")
