"""brokerage_declaration: his own brokerage per executed order, per broker (TICKET-1113)

One row per declaration, insert-only. ``per_order`` is a Decimal as text, like trip.fees; NULL
is a clearing declaration that returns that broker to its published plan.

# Numbering: this takes 0023, down_revision '0021' (the head today). Pawan, 30 Nov: another
# unpushed branch (#264) also wants 0023; whichever lands first keeps it and the other renumbers.

Revision ID: 0023
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

import services.production.db.types as dbtypes

revision = "0023"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brokerage_declaration",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trader_id", sa.Integer(), nullable=False),
        sa.Column("broker", sa.String(length=32), nullable=False),
        sa.Column("per_order", dbtypes.DecimalText(), nullable=True),
        sa.Column("declared_at", dbtypes.AwareDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["trader_id"],
            ["trader.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("brokerage_declaration")
