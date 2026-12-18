"""broker_asked: what traders picked on step 1 that Scope can't read yet (TICKET-1270)

One row each time a trader picks a broker whose file Scope has no reader for, or types a broker
name that is not in the list. The admin page counts them, so the next reader is built where
traders ask. No trader id, no file, no trade: only the broker's key or the name as typed
(letters, digits and spaces, 40 at most). A new table only: no existing row or column changes.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "broker_asked",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("broker_key", sa.String(32), nullable=True),
        sa.Column("name", sa.String(40), nullable=True),
        sa.Column("asked_at", dbtypes.AwareDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("broker_asked")
