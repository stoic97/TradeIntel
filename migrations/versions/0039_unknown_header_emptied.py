"""unknown_header emptied once: rows kept under the first rule can't be judged again (TICKET-1322)

The first rule for an unknown upload's header could keep a preamble line, such as a client's
name split into cells. The rule now keeps a line only when it heads a table, but a stored row
holds only its names: not the rows that were under it, and not its case. So no stored row can
be checked again, and every one is deleted, once. The table refills under the new rule as
unknown files arrive. Nothing else changes: no table or column.

0037 (the table) is main's head; 0038 is taken by an open pull request (the confirmed column
maps). This one follows main's head; whichever of the two lands later re-points its
``down_revision``.

Revision ID: 0039
Revises: 0038
"""

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM unknown_header")


def downgrade() -> None:
    """The deleted rows are not restored: they were the ones that could not be trusted."""
