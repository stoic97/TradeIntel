"""broker_app.missed_days: the days the after-close sync found his key ended (TICKET-1338)

After each trading day a server job fetches every live broker connection. A failed fetch and an
ended key are kept on #486's model (0042's fetch_failed / fetch_failed_at, and an ended key
deleted at once by ``broker_connection.lapse``); the one fact that model has no place for is a
day the job could not read because his day's key had ended, for a broker whose API gives only the
day's trades. That is this column:

- broker_app.missed_days: those trading days, ISO dates separated by spaces, in the form of
  fetched_days (0041). Empty for every app kept before this column.

Plain sa.Text: no application import (R2, 1153). Chained after 0042, main's head when this was
written; 0044 and 0045 are open on 0042 too, so whichever of the three lands later re-points its
``down_revision``.

Revision ID: 0046
Revises: 0042
"""

import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("broker_app") as batch:
        batch.add_column(sa.Column("missed_days", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("broker_app") as batch:
        batch.drop_column("missed_days")
