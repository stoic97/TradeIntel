"""broker_connection.sync_state and sync_reason, broker_app.missed_days (TICKET-1338)

After each trading day a server job fetches every live broker connection. What it finds is kept
on the rows it found it on:

- broker_connection.sync_state: "reconnect" when the key had ended (the job never sends it), or
  "failed"; empty when the last fetch worked or a new key was kept. Every row kept before this
  column stays empty.
- broker_connection.sync_reason: a short reason word for "failed".
- broker_app.missed_days: the trading days the job found his day's key ended, ISO dates separated
  by spaces, in the form of fetched_days (0041). Empty for every app kept before this column.

Plain sa.String and sa.Text: no application import (R2, 1153).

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
        batch.add_column(sa.Column("sync_state", sa.String(16), nullable=True))
        batch.add_column(sa.Column("sync_reason", sa.String(16), nullable=True))
    with op.batch_alter_table("broker_app") as batch:
        batch.add_column(sa.Column("missed_days", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("broker_app") as batch:
        batch.drop_column("missed_days")
    with op.batch_alter_table("broker_connection") as batch:
        batch.drop_column("sync_reason")
        batch.drop_column("sync_state")
