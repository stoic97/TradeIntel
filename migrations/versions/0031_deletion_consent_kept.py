"""deletion_consent_kept: the record that a deleted account consented (TICKET-1209)

Both deletion pages promise two kept rows: that the account agreed, and that it asked to be
deleted and was. Only the second was kept. This table holds the first: one row per consent the
account gave, its version and when, and the id of the deletion record it goes with. No account
id, no name, no file, no trade, no figure. A new table only: no existing row or column changes.

Revision ID: 0031
Revises: 0030
"""
import sqlalchemy as sa
from alembic import op

from services.production.db import types as dbtypes

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'deletion_consent_kept',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('deletion_record_id', sa.Integer(),
                  sa.ForeignKey('deletion_record.id'), nullable=False),
        sa.Column('terms_version', sa.String(32), nullable=False),
        sa.Column('given_at', dbtypes.AwareDateTime(), nullable=False),
    )
    op.create_index('ix_deletion_consent_kept_deletion_record_id',
                    'deletion_consent_kept', ['deletion_record_id'])


def downgrade() -> None:
    op.drop_index('ix_deletion_consent_kept_deletion_record_id',
                  table_name='deletion_consent_kept')
    op.drop_table('deletion_consent_kept')
