"""foreign_key_indexes: an index on every foreign-key column (TICKET-1208)

Removing a row makes SQLite look for rows still pointing at it, and with no index on the
pointing column that is a pass over the whole table for each row removed. Deleting one account
read every other account's trade charges once per trade of his, long enough with the write lock
held for "Delete everything" to fail. Indexes only: no row and no column changes.

Revision ID: 0030
Revises: 0029
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

INDEXED = (
    ("adherence_event", "trader_id"),
    ("bar_day_range", "import_id"),
    ("bar_figure_job", "trader_id"),
    ("bar_path_summary", "import_id"),
    ("bar_trade_figure", "import_id"),
    ("brokerage_declaration", "trader_id"),
    ("challenge", "trader_id"),
    ("chapter_feedback", "import_id"),
    ("charge_statement", "raw_file_id"),
    ("charge_statement", "trader_id"),
    ("consent_event", "trader_id"),
    ("day_limit_declaration", "trader_id"),
    ("dwell_event", "trader_id"),
    ("fact_read", "import_id"),
    ("guess_answer", "import_id"),
    ("import", "raw_file_id"),
    ("import", "supersedes_import_id"),
    ("import", "trader_id"),
    ("import_row", "import_id"),
    ("journal", "import_id"),
    ("journal", "trader_id"),
    ("journal_day_answer", "journal_id"),
    ("journal_day_answer", "trader_id"),
    ("journal_field_entry", "journal_id"),
    ("journal_remember_answer", "journal_id"),
    ("open_position", "import_id"),
    ("pre_trade_note", "trader_id"),
    ("raw_file", "trader_id"),
    ("report_feedback", "import_id"),
    ("risk_budget_declaration", "trader_id"),
    ("rule_declaration", "trader_id"),
    ("skipped_trip", "import_id"),
    ("trading_day_version", "trader_id"),
    ("trip", "risk_budget_ref"),
    ("trip_charge", "import_id"),
    ("trip_charge", "trip_row_id"),
    ("wtp_answer", "journal_id"),
    ("wtp_answer", "trader_id"),
    ("wtp_asked", "journal_id"),
)
"""(table, column): each foreign-key column that no index or unique constraint led with."""


def upgrade() -> None:
    for table, column in INDEXED:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table, column in reversed(INDEXED):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
