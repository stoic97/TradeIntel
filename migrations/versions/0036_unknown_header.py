"""unknown_header: the column names of an upload no broker's map reads (TICKET-1287)

When an uploaded file matches no map, Scope keeps its header, normalised, so the next map can
be drafted from it (``cli draft-map``). Only the column names: no row, no file name (a file name
can carry an account id), no account id, no trader id. One row per header, with a count and the
first and last time it was seen; the admin page lists them. A new table only: no existing row or
column changes.

0034 and 0035 are taken by open pull requests (the broker chip, and an option held past its
expiry). This one follows main's head, 0033; whichever of them lands after it re-points its
``down_revision``.

Revision ID: 0036
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = "0036"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "unknown_header",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(64), nullable=False, unique=True),
        sa.Column("columns", sa.Text(), nullable=False),
        sa.Column("seen_count", sa.Integer(), nullable=False),
        sa.Column("first_seen", dbtypes.AwareDateTime(), nullable=False),
        sa.Column("last_seen", dbtypes.AwareDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("unknown_header")
