"""visit_count: the path from the link to a first report, counted a day and a step at a time

One row a day for each of three steps: the door, the sample's home and the login screen, served
to someone signed out (TICKET-1256). A day, a step and a number; nothing about the visitor is
stored with it. A new table only: no existing row or column changes.

Numbered 0049 on 0044, main's head (its chain runs 0042, 0045, 0044): 0046 to 0048 are held by open branches, and whichever merges
after another takes the next number.

Revision ID: 0049
Revises: 0044
"""

import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "visit_count",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("step", sa.String(16), primary_key=True),
        sa.Column("n", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("visit_count")
