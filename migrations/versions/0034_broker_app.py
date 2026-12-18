"""broker_app: the app a trader made on his broker's developer site (TICKET-1276)

For a broker whose daily sign-in needs the trader's own app (Zerodha's Kite Connect), the app's
key and secret, encrypted with the file key, and his broker account's id, which each sign-in must
match. The founder's ruling of 18 Dec 2026 on the broker-connect epic keeps them until he
disconnects or deletes his account, so each morning he only signs in. One row per trader per
broker; the unique constraint leads with trader_id, so the foreign key needs no index of its own.
A new table only: no existing row or column changes.

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "broker_app",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("broker", sa.String(32), nullable=False),
        sa.Column("client_id", sa.String(32), nullable=False),
        sa.Column("key_ciphertext", sa.Text(), nullable=False),
        sa.Column("secret_ciphertext", sa.Text(), nullable=False),
        sa.Column("saved_at", dbtypes.AwareDateTime(), nullable=False),
        sa.UniqueConstraint("trader_id", "broker", name="uq_broker_app_trader_broker"),
    )


def downgrade() -> None:
    op.drop_table("broker_app")
