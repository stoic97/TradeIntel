"""broker_connection: the account a key is for, and when the fetch now running began (TICKET-1279)

Step 3 shows his broker account in a chip on every signed-in page, masked but for its last 4,
and runs one fetch at a time. Two nullable columns on the table 0017 made:

- account: the broker's own id for his account (Dhan's Client ID), the one he typed and the token
  was matched to at connect. Empty for a row kept before this column, which shows no account.
- fetch_started_at: when the fetch now running began; empty when none runs. A second fetch is
  refused while it is set and recent, and a value left by a run that never finished goes stale.

The column type is written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028 uses:
no application import (R2, 1153).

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
    with op.batch_alter_table("broker_connection") as batch:
        batch.add_column(sa.Column("account", sa.String(32), nullable=True))
        batch.add_column(sa.Column("fetch_started_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("broker_connection") as batch:
        batch.drop_column("fetch_started_at")
        batch.drop_column("account")
