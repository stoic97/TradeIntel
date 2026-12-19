"""unknown_header: the column names of an upload no broker's map reads (TICKET-1287)

When an uploaded file matches no map, Scope keeps its header, normalised, so the next map can
be drafted from it (``cli draft-map``). Only the column names: no row, no file name (a file name
can carry an account id), no account id, no trader id. One row per header, with a count and the
first and last time it was seen; the admin page lists them. A new table only: no existing row or
column changes.

0035 (an option held past its expiry) is main's head; 0034 is taken by an open pull request
(the broker chip). This one follows main's head; whichever of the two lands later re-points
its ``down_revision``.

Revision ID: 0037
Revises: 0036
"""

import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = "0037"
down_revision = "0036"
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
