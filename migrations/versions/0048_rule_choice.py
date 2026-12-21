"""rule_choice: keep or pause, tapped on a rule's card or the month's list of his rules

A rule row is insert-only (design section 3), so pausing a rule never updates it: the pause is
its own row here, with the India date he tapped, and the rules are read with that date as their
``applies_to``. "keep" is kept the same way; the card asks again only from the days after it.
One new table, with the index 0030 gives every foreign key no unique constraint leads. No existing
row or column changes.

The timestamp column is written as sa.DateTime(), the frozen snapshot of AwareDateTime that 0028
uses: no application import (R2, 1153).

0047 is the head of the branch this stacks on (#501); 0044 to 0046 are taken by open pull
requests. Whichever lands later re-points its ``down_revision`` to main's head at that time.

Revision ID: 0048
Revises: 0047
"""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rule_choice",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trader_id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.Integer(), nullable=False),
        sa.Column("choice", sa.String(length=16), nullable=False),
        sa.Column("on_day", sa.String(length=10), nullable=False),
        sa.Column("chosen_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["rule_id"], ["rule_declaration.id"]),
        sa.ForeignKeyConstraint(["trader_id"], ["trader.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rule_choice_rule_id", "rule_choice", ["rule_id"])
    op.create_index("ix_rule_choice_trader_id", "rule_choice", ["trader_id"])


def downgrade() -> None:
    op.drop_index("ix_rule_choice_trader_id", table_name="rule_choice")
    op.drop_index("ix_rule_choice_rule_id", table_name="rule_choice")
    op.drop_table("rule_choice")
