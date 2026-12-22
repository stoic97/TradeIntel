"""google_sign_in: the Google account an account signs in with (Continue with Google)

One row per account that chose Continue with Google: the account, Google's own id for the Google
account (``google_sub``, how the account is found), its email (shown to him, never used to find
the account), and when it was connected. Nothing else of Google's. A new table only: no existing
row or column changes. His own record: account deletion removes it with him.

The timestamp column is written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028
and 0048 use: no application import (R2, 1153).

Revision ID: 0050
Revises: 0049
"""

import sqlalchemy as sa
from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "google_sign_in",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("google_sub", sa.String(255), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("google_sub", name="uq_google_sign_in_sub"),
        sa.UniqueConstraint("trader_id", name="uq_google_sign_in_trader"),
    )


def downgrade() -> None:
    op.drop_table("google_sign_in")
