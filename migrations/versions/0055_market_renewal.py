"""market_renewal: what lets the server renew the day's Fyers token

One new table, one row at most: Fyers' refresh token and the account's PIN, each only as Fernet
ciphertext under the file key, with the day the refresh token ends and who kept it. No existing
table changes.

Numbered 0055 on 0054 (password_reset_token), main's head.

Revision ID: 0055
Revises: 0054
"""

import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_renewal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("refresh_ciphertext", sa.Text(), nullable=False),
        sa.Column("refresh_expires_at", sa.DateTime(), nullable=False),
        sa.Column("pin_ciphertext", sa.Text(), nullable=True),
        sa.Column("kept_at", sa.DateTime(), nullable=False),
        sa.Column("kept_by", sa.String(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("market_renewal")
