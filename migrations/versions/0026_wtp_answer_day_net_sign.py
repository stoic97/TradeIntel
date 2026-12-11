"""wtp_answer.day_net_sign: the sign of the day's net, kept with each pay answer (TICKET-1185)

1158's ruling (Pawan, 5 Dec 2026): the pay question's answers become the input to a pricing
decision, so a winning day's answer and a losing day's answer must be readable apart. One
nullable column: 1, -1 or 0. Answers given before it stay empty; none is worked out for them
after the fact. Nullable and nothing to fill, so a deploy carrying it is Path A.

Written as 0026 on 0025, while #264 also holds 0026: whichever of the two merges second
renumbers (Pawan, 17 Nov 2026).

Revision ID: 0026
Revises: 0025
"""
import sqlalchemy as sa
from alembic import op

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('wtp_answer') as batch:
        batch.add_column(sa.Column('day_net_sign', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('wtp_answer') as batch:
        batch.drop_column('day_net_sign')
