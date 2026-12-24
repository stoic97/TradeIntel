"""charges_told: a trader whose figures now take off calculated charges is told once

One empty column on trader: when he was shown the line saying so (TICKET-1413). Empty for every
existing trader, and it stays empty for one whose figures never changed. No existing row or
column changes.

Numbered 0053 on 0052, main's head.

Revision ID: 0053
Revises: 0052
"""

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN, not a batch: a batch rebuilds ``trader``, which every other table points at.
    op.add_column("trader", sa.Column("charges_told_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("trader", "charges_told_at")
