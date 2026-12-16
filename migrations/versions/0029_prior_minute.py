"""prior_minute: each trade's minute-before and 30-minutes-after reading (TICKET-899)

One nullable column on ``bar_trade_figure``: the trade's direction, the sign of the market's move
in the minute before the entry minute and of each after-entry move, or the reason there is none,
as JSON. Signs and reasons only: no price, no rupee. The page counts them and works out the
shuffle band when it is built, so the report filter and the band stay together. Older rows stay
empty until their import is worked out again.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bar_trade_figure") as batch:
        batch.add_column(sa.Column("prior_minute", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bar_trade_figure") as batch:
        batch.drop_column("prior_minute")
