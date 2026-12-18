"""underlying_close, trip.held_to_expiry: an option held to expiry is settled (TICKET-1285)

A new table of each index's official close on a day, as plain text, kept by the market sync off
the web app and read by an upload to settle an option no row closed. It names an underlying and
a day, never a trader. And one nullable column on trip: whether the exchange closed it at expiry.
Every trip stored before this keeps NULL; none of them was.

Revision ID: 0035
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "underlying_close",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("underlying", sa.String(40), nullable=False),
        sa.Column("day", sa.String(10), nullable=False),
        sa.Column("close", sa.String(32), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("fetched_on", sa.String(10), nullable=False),
        sa.UniqueConstraint("underlying", "day"),
    )
    with op.batch_alter_table("trip") as batch:
        batch.add_column(sa.Column("held_to_expiry", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("trip") as batch:
        batch.drop_column("held_to_expiry")
    op.drop_table("underlying_close")
