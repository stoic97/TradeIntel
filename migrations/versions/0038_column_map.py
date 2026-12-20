"""column_map: the columns a trader confirmed, for a broker with no checked reader (TICKET-1288)

A file from a broker Scope has no checked reader for is read from the columns the trader
confirms: Scope proposes the symbol, buy or sell, quantity, price, date and time columns, and he
confirms or changes each by tapping a column header. This table keeps what he confirmed, one row
per trader, broker and layout, and the upload waiting on it. A new table only: no existing row or
column changes. His own record: account deletion removes it with him.

0036 is main's head (the broker connection's account, #420). 0037 is the unknown-header store
this branch is stacked on (#437); this one follows it. Whichever lands later re-points its
``down_revision``.

Revision ID: 0038
Revises: 0037
"""

import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "column_map",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("broker_key", sa.String(32), nullable=False),
        sa.Column("broker_name", sa.String(40), nullable=False),
        sa.Column("header", sa.Text(), nullable=False),
        sa.Column("columns", sa.Text(), nullable=False),
        sa.Column("pending", sa.Text(), nullable=True),
        sa.Column("created_at", dbtypes.AwareDateTime(), nullable=False),
        sa.Column("confirmed_at", dbtypes.AwareDateTime(), nullable=True),
        sa.UniqueConstraint("trader_id", "key", "broker_key"),
    )


def downgrade() -> None:
    op.drop_table("column_map")
