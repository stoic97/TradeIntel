"""broker_connection: the key kept between visits, with the broker's expiry and the last fetch (TICKET-1186)

TICKET-1062's ruling B (Pawan, 25 Nov 2026, comment 17392): the key is kept, encrypted, between
visits, and deleted at whichever comes first: he disconnects, he deletes his account, or the
broker's own key expires. Two columns on the table 0017 made:

- key_expires_at, NOT NULL: when the broker's key stops working, from the broker's own answer.
  Every kept key has one, so a key with no end can never be stored.
- last_fetched_at, nullable: when the last fetch began; empty until the first.

token_ciphertext is already NOT NULL from 0017, the table's first migration (Pawan's note on
TICKET-1061, comment 17977), and is not touched.

Any row already here was written under consent version 1, which said the key is deleted when
its fetch ends, and carries no expiry; none is carried into version 2. None exists: nothing on
main ever called store_key, and production has no broker table (comment 17961).

The column type is written as sa.DateTime(), a frozen snapshot of AwareDateTime (whose impl is
DateTime): no application import (R2, 1153). Two tests pin it: the snapshot compiles to the live
type's DDL today, and the migration still runs if the live type changes.

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM broker_connection")
    # SQLite cannot add a NOT NULL column with no default in place; the empty table is rebuilt.
    with op.batch_alter_table("broker_connection", recreate="always") as batch:
        batch.add_column(sa.Column("key_expires_at", sa.DateTime(), nullable=False))
        batch.add_column(sa.Column("last_fetched_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("broker_connection", recreate="always") as batch:
        batch.drop_column("last_fetched_at")
        batch.drop_column("key_expires_at")
