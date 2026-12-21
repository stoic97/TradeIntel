"""broker_connection: when the last sync failed, and its kind of failure

The accounts list on the Account page says "Sync failed: {reason}" for a connection whose last
sync did not finish, so the failure has to outlive the request that saw it. Two nullable columns
on the table 0017 made:

- fetch_failed_at: when the last sync that did not finish began; empty once a sync finishes.
- fetch_failed: the kind of failure, one short word the page turns into a reason in its own words
  (never an error's text, which could carry a broker's message).

The column type is written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028 uses:
no application import (R2, 1153). Chained after 0041 (broker_app), the head of the branch this
stacks on.

Revision ID: 0042
Revises: 0041
"""

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("broker_connection") as batch:
        batch.add_column(sa.Column("fetch_failed_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("fetch_failed", sa.String(16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("broker_connection") as batch:
        batch.drop_column("fetch_failed")
        batch.drop_column("fetch_failed_at")
