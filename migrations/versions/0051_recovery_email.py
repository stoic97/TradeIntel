"""recovery_email: the email an account gives for its password reset links

One row per account that added one: the account, the email, when it was added, and when he opened
the link sent to it (``confirmed_at``; a reset link goes only to a confirmed email). A new table
only: no existing row or column changes. His own record: account deletion removes it with him.

The timestamp columns are written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028
and 0048 use: no application import (R2, 1153).

Revision ID: 0051
Revises: 0050
"""

import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recovery_email",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trader_id", sa.Integer(), sa.ForeignKey("trader.id"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("trader_id", name="uq_recovery_email_trader"),
    )


def downgrade() -> None:
    op.drop_table("recovery_email")
