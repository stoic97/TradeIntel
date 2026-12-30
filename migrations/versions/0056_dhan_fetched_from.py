"""dhan_fetched_from: the earliest day a broker's trade history has given this connection

One new nullable column on broker_connection, the India day (YYYY-MM-DD) of the earliest trade a
fetch has brought. Existing rows stay empty until their next sync. No other table changes.

Numbered 0056 on 0055 (market_renewal), main's head.

Revision ID: 0056
Revises: 0055
"""

import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("broker_connection", sa.Column("fetched_from", sa.String(length=10)))


def downgrade() -> None:
    op.drop_column("broker_connection", "fetched_from")
