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


# D9 FINAL (TICKET-1113, ticket description): the brokerage section, verbatim.
HEADING = "Your brokerage"
FIELD_LABEL = "Your ₹ per executed order"
UNDER_FIELD = ("It takes the place of the plan's ₹ per executed order wherever charges are "
               "counted, on old trades and new. Leave it empty to use the published plan.")
SAVED = ("Saved. Your charges are calculated again, with {broker} brokerage at {amount} per "
         "executed order.")
CLEARED = ("Saved. Your charges are calculated again, with {broker} brokerage from their "
           "published plan.")

# The plan line's shape is D9 FINAL; the cap and minimum wording and the kind in brackets are
# pending the founder's sign-off on the rendered lines (TICKET-1113). {amount} and {pct} are
# filled by the template through Figure.
PLAN_LINE = "{broker}{kind}: {amount} per executed order"
PLAN_KIND = " ({kind})"
PLAN_CAP = ", or {pct}% of the order's value if that is lower"
PLAN_MIN = ", and at least {amount}"
PLAN_MIN_LIMIT = " (never more than {pct}% of the order's value)"
PLAN_TAIL = " — their published plan, as it read on {day}."

# pending D9 (TICKET-1113): not in the ticket's wording.
NOT_A_FIGURE = ("That is not an amount in rupees. Nothing was saved. Leave it empty to use "
                "the published plan.")
NOT_YOUR_BROKER = "That broker is not in your record. Nothing was saved."

KIND_NAMES = {"OPT": "options", "FUT": "futures", "EQ_INTRADAY": "intraday shares",
              "EQ_DELIVERY": "delivery shares"}
