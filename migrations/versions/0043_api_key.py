"""api_key: the keys an account's own system calls Scope's API with

One row per key: the account it acts as, the SHA-256 of the key (the key itself is shown once
and never kept), the first characters that name it in the account's list, when it was made, last
used and revoked. A new table only: no existing row or column changes. His own record: account
deletion removes it with him.

0039 is main's head. 0040, 0041 and 0042 are taken by open pull requests; this one follows main's
head, and whichever lands later re-points its ``down_revision``.

Revision ID: 0043
Revises: 0039
"""

import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = "0043"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_key",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("prefix", sa.String(16), nullable=False),
        sa.Column("created_at", dbtypes.AwareDateTime(), nullable=False),
        sa.Column("last_used_at", dbtypes.AwareDateTime(), nullable=True),
        sa.Column("revoked_at", dbtypes.AwareDateTime(), nullable=True),
        sa.UniqueConstraint("key_hash", name="uq_api_key_hash"),
    )
    op.create_index("ix_api_key_trader_id", "api_key", ["trader_id"])


def downgrade() -> None:
    op.drop_index("ix_api_key_trader_id", table_name="api_key")
    op.drop_table("api_key")
