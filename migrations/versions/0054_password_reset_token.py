"""password_reset_token: a mailed reset link, kept only as the hash of its token

One row per reset link mailed and not yet used: the account, the SHA-256 of the token, and when
it was made (a link lasts 30 minutes from then), with an index on the account so /delete
finds his rows without a pass over the table. The token itself is never stored. A new table
only: no existing row or column changes. His own record: account deletion removes it with him.

The timestamp column is written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028
and 0051 use: no application import.

Revision ID: 0054
Revises: 0053
"""

import sqlalchemy as sa
from alembic import op

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "password_reset_token",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("token_hash", name="uq_password_reset_token_hash"),
    )
    op.create_index("ix_password_reset_token_trader_id", "password_reset_token", ["trader_id"])


def downgrade() -> None:
    op.drop_index("ix_password_reset_token_trader_id", table_name="password_reset_token")
    op.drop_table("password_reset_token")
