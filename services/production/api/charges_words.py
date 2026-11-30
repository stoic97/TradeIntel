"""The words for charges we calculated, in one place.

Every constant is pending the founder's wording decision (D9). Templates fill the figures in
through ``Figure``, so a placeholder here marks where the number goes, never a number.
"""

# pending D9 (TICKET-1111)
CALCULATED_LINE = "Charges (calculated, not from your broker): {rupees}."

# pending D9 (TICKET-1111)
WHAT_WE_READ = "no — calculated, not from your broker"

# pending D9 (TICKET-1111)
BEFORE_TABLE_ONE = "1 trade before {day} has no charges counted: the rates start that day."

# pending D9 (TICKET-1111)
BEFORE_TABLE_MANY = "{n} trades before {day} have no charges counted: the rates start that day."

# pending D9 (TICKET-1111)
DHAN_ORDERS = ("If you placed more than one order to open or close a trade, your brokerage is "
               "higher than shown.")

DHAN = "dhan"


def table_start() -> str:
    """The day the rate table starts, written as the pages write a day."""
    from services.production.api import formatting
    from services.production.charges import rates

    start, _rows, _raw = rates.load()
    return formatting.day(start.isoformat())


def is_dhan(adapter_id: str | None) -> bool:
    return bool(adapter_id) and adapter_id.lower().startswith(DHAN)
