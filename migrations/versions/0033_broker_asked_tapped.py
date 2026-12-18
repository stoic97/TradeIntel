"""broker_asked.tapped: an ask made on step 2, apart from the pick on step 1 (TICKET-1272)

Step 2 says plainly when Scope can't read a broker's file yet, and offers one tap, "Ask Scope to
read" it. That tap is a row in ``broker_asked`` with ``tapped`` true; the pick on step 1 that
brought him there stays a row with ``tapped`` false, so the admin page counts the two apart.
Still no trader id. Every row already there is a step-1 pick, so the column starts false.

Revision ID: 0033
Revises: 0032
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("broker_asked") as batch:
        batch.add_column(
            sa.Column("tapped", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("broker_asked") as batch:
        batch.drop_column("tapped")
