"""The words for charges we calculated, in one place.

D9 signed 30 Nov: the sentences below are the signed ones. Templates fill the figures in
through ``Figure``, so a placeholder here marks where the number goes, never a number.
"""

from typing import cast

# A reading made from the columns he confirmed, for a broker with no checked reader: no charges
# are added to it, from a file or worked out, until a checked reader reads it. Said on the
# charges step in place of its offer of a file. New words, for D9 on the ticket.
NO_CHECKED_READER = (
    "Charges can't be added until Scope has a checked reader for {broker}. "
    "Until then, your result is before charges."
)
NOTHING_ADDED = "Nothing was added."

# D9 signed 30 Nov (TICKET-1111)
CALCULATED_LABEL = "Charges (calculated, not from your broker)"
CALCULATED_LINE = CALCULATED_LABEL + ": {rupees}."

# Calculated charges by default: the tap for the result before them, and the way to
# change the brokerage in them. New words, for D9 on the ticket.
SEE_BEFORE = "See before charges"
BEFORE_LINE = "Before charges: {rupees}."
CHANGE_BROKERAGE = "Change your brokerage"

# What the gross line says in place of "We do not estimate what is not in your file", which no
# longer holds for charges. True of every record it is on: trades the rate table can't price, a
# broker with no plan, a reading from before charges were calculated. For D9 on the ticket.
NOT_CALCULATED = "Scope has not calculated charges for these trades."

# Said once on Home to a trader whose figures were before charges and now take off calculated
# ones (charges.record.changed_by_charges). For D9 on the ticket.
TOLD_ONCE = (
    "Your figures have changed. They now take off charges Scope calculated from the published "
    "rates and your brokerage, not charges from your broker. Your result before charges is one "
    "tap away, under Net P&L."
)

# The charges step where the charges are already calculated. For D9 on the ticket.
STEP_TITLE = "Your charges"
STEP_BEFORE = "Before charges"
STEP_AFTER = "After charges"
PICK = "Choose what you pay per executed order"

# The charges step where the charges are his broker's own, from the file he uploaded or from
# his connection (charges.record.own_charges): they are in his record already, so nothing is
# offered to add. The label is charges.waterfall.own_name. New words, for D9 on the ticket.
OWN_ALREADY = {
    "file": "Your file already has {broker}'s charges, so there is nothing to add.",
    "connection": "Your connection already gives {broker}'s charges, so there is nothing to add.",
}
# Beside them, on a record read from two files (Dhan's trade-level file and Global
# Transactions), the trades only the file without charges has: their charges are worked out.
# Not CALCULATED_LABEL, which is kept off a record whose broker states its charges. For D9.
OWN_OTHER = "Charges Scope worked out from the published rates"

# On a record from his connection, how many of its trades his broker sent with no charges of
# their own: theirs are the ones worked out. New words, for D9 on the ticket. {one} and {many}
# are the record's unit ("trade", "trades"), {n} is filled through Figure.
OWN_WORKED_OUT_ONE = (
    "1 {one} came from {broker} with no charges, so Scope worked out its charges from the "
    "published rates."
)
OWN_WORKED_OUT_MANY = (
    "{n} {many} came from {broker} with no charges, so Scope worked out theirs from the "
    "published rates."
)


def worked_out_line(broker: str, n: int, unit) -> str | None:
    """How many of a connection's trades (in the record's ``unit``) came with no charges of the
    broker's own; None at 0."""
    from services.production.api import formatting
    from services.production.api.figures import Figure, through_figure

    if n <= 0:
        return None
    if n == 1:
        return OWN_WORKED_OUT_ONE.format(one=unit.one, broker=broker)
    counted = through_figure(formatting.count)(Figure(n, unit.many))
    return OWN_WORKED_OUT_MANY.format(n=counted, many=unit.many, broker=broker)


# D9 signed 30 Nov (TICKET-1111)
WHAT_WE_READ = "no — calculated, not from your broker"

# D9-signed on the Dhan Global Transactions ticket, 19 Dec 2026: his broker's own charges.
STATED_READ = "yes — your broker's own figures"

# A trade opened before the rate table starts (charges.compute.BEFORE_TABLE): each side is
# priced on its own date, so a trade opened before it has no calculated charge even when it
# closed after it, and the line says "opened". Reworded from the signed 30 Nov line ("has no
# charges counted"), then from "is before"; the signed close, "the rates start that day", is
# kept. New words, for D9 on the ticket.
BEFORE_TABLE_ONE = (
    "1 trade was opened before {day}, so its charges aren't included: the rates start that day."
)

# As above, the plural.
BEFORE_TABLE_MANY = (
    "{n} trades were opened before {day}, so their charges aren't included: the rates start "
    "that day."
)

# The other reasons the pricing step gives for a trade it can't price (charges.compute.WHY),
# one line each. New words, for D9 on the ticket.
SEGMENT_ONE = (
    "1 trade's charges aren't included: the rate table has no rate for its segment on its exchange."
)
SEGMENT_MANY = (
    "{n} trades' charges aren't included: the rate table has no rate for their segment on "
    "their exchange."
)
INSTRUMENT_ONE = "1 trade's charges aren't included: the rate table has no rate for its instrument."
INSTRUMENT_MANY = (
    "{n} trades' charges aren't included: the rate table has no rate for their instruments."
)
BROKER_ONE = "1 trade's charges aren't included: Scope has no brokerage plan for its broker."
BROKER_MANY = "{n} trades' charges aren't included: Scope has no brokerage plan for their brokers."
# A trade stored before its reason was kept: no reason is guessed.
UNSAID_ONE = "1 trade's charges aren't included: the rate table can't price it."
UNSAID_MANY = "{n} trades' charges aren't included: the rate table can't price them."

NOT_PRICED = {
    "before_table": (BEFORE_TABLE_ONE, BEFORE_TABLE_MANY),
    "segment": (SEGMENT_ONE, SEGMENT_MANY),
    "instrument": (INSTRUMENT_ONE, INSTRUMENT_MANY),
    "broker": (BROKER_ONE, BROKER_MANY),
    "unsaid": (UNSAID_ONE, UNSAID_MANY),
}
"""Each reason's line, singular and plural, keyed as the pricing step stores the reason."""

# An option held to expiry in the money owes exercise STT, and the rate table has
# no row for it, so it is not in the calculated charges. New words, for D9 on the ticket.
EXERCISE_STT_ONE = (
    "Exercise STT on 1 option held to expiry in the money is not included: "
    "the rate table has no row for it."
)
EXERCISE_STT_MANY = (
    "Exercise STT on {n} options held to expiry in the money is not included: "
    "the rate table has no row for it."
)

# A Journal whose trades are some after charges and some not says how many of each,
# once. "Result is net" is the Journal's own signed words; the counts are new, for D9.
NET_ON_ONE = "Result is net on 1 trade."
NET_ON_MANY = "Result is net on {n} trades."
GROSS_ON_ONE = "Result is gross on 1 trade: your export carries no charges for it."
GROSS_ON_MANY = "Result is gross on {n} trades: your export carries no charges for them."


def not_priced_line(why: str, n: int, day: str) -> str:
    """The line for ``n`` trades the rate table can't price for one reason, as text (a
    Journal's paragraphs are escaped text; the record page fills the count through Figure
    itself)."""
    from services.production.api import formatting

    one, many = NOT_PRICED[why]
    if n == 1:
        return one.replace("{day}", day)
    return many.replace("{day}", day).replace("{n}", formatting.count(n))


def basis_lines(basis, gross_line: str) -> list[str]:
    """What a Journal says, once, about its figures' basis. Every trade after
    charges: nothing here, and the trades' line says "Result is net." None: the gross line, or
    the rate table's line where that is why. Some of each: how many of each."""
    if basis.all_net or not (basis.net or basis.unpriced or basis.gross):
        return []
    from services.production.api import formatting

    lines = []
    if basis.net:
        lines.append(
            NET_ON_ONE
            if basis.net == 1
            else NET_ON_MANY.replace("{n}", formatting.count(basis.net))
        )
    if basis.unpriced:
        day = table_start()
        lines.extend(not_priced_line(why, n, day) for why, n in basis.not_priced)
    if basis.gross:
        if not basis.net and not basis.unpriced:
            lines.append(gross_line)
        else:
            lines.append(
                GROSS_ON_ONE
                if basis.gross == 1
                else GROSS_ON_MANY.replace("{n}", formatting.count(basis.gross))
            )
    return [" ".join(lines)]


# D9 signed 30 Nov (TICKET-1111)
DHAN_ORDERS = (
    "If you placed more than one order to open or close a trade, your brokerage is "
    "higher than shown."
)

# D9 signed 7 Dec, word for word: the sample's line, where a real page carries its charges
# line. The sample's trades are made up, so it stays gross (ruled 1 Dec); a real report counts.
SAMPLE_BEFORE_CHARGES = (
    "These figures are before charges, because the sample's trades are "
    "made up. Your own report counts your charges."
)

DHAN = "dhan"


def table_start() -> str:
    """The day the rate table starts, written as the pages write a day."""
    from services.production.api import formatting
    from services.production.charges import rates

    start, _rows, _raw = rates.load()
    return formatting.day(start.isoformat())


def is_dhan(adapter_id: str | None) -> bool:
    # .lower() is reached only when adapter_id is truthy, so a str
    return bool(adapter_id) and cast(str, adapter_id).lower().startswith(DHAN)


ONE_ORDER_A_SIDE = (DHAN, "upstox", "angelone", "fyers")
"""Readers whose file gives no order Scope can count, so each side of a trade is priced as one
executed order (pipeline ``_orders``), and DHAN_ORDERS is true of them all."""


def counts_one_order_a_side(adapter_id: str | None) -> bool:
    # .lower() is reached only when adapter_id is truthy, so a str
    return bool(adapter_id) and cast(str, adapter_id).lower().startswith(ONE_ORDER_A_SIDE)


# D9 FINAL (TICKET-1113, ticket description): the brokerage section, verbatim.
HEADING = "Your brokerage"
FIELD_LABEL = "Your ₹ per executed order"
UNDER_FIELD = (
    "It takes the place of the plan's ₹ per executed order wherever charges are "
    "counted, on old trades and new. Leave it empty to use the published plan."
)
SAVED = (
    "Saved. Your charges are calculated again, with {broker} brokerage at {amount} per "
    "executed order."
)
CLEARED = (
    "Saved. Your charges are calculated again, with {broker} brokerage from their published plan."
)

# The plan line's shape is D9 FINAL; the cap and minimum wording and the kind in brackets are
# D9 signed 1 Dec (TICKET-1113). {amount} and {pct} are filled by the template through Figure.
PLAN_LINE = "{broker}{kind}: {amount} per executed order"
PLAN_KIND = " ({kind})"
PLAN_CAP = ", or {pct}% of the order's value if that is lower"
PLAN_MIN = ", and at least {amount}"
PLAN_MIN_LIMIT = " (never more than {pct}% of the order's value)"
PLAN_TAIL = " — their published plan, as it read on {day}."

# D9 signed 1 Dec (TICKET-1113): the two refusal lines.
NOT_A_FIGURE = (
    "That is not an amount in rupees. Nothing was saved. Leave it empty to use the published plan."
)
NOT_YOUR_BROKER = "That broker is not in your record. Nothing was saved."

KIND_NAMES = {
    "OPT": "options",
    "FUT": "futures",
    "EQ_INTRADAY": "intraday shares",
    "EQ_DELIVERY": "delivery shares",
}


def _rupees(value) -> str:
    """An amount of his as the pages write one, through Figure, paise kept."""
    from services.production.api import formatting
    from services.production.api.figures import Figure, through_figure

    # The page's own |rupees filter is this wrapper over formatting.rupees.
    return through_figure(formatting.rupees)(Figure(value, "rupees"), signed=False, exact=True)


def _percent(value) -> str:
    from services.production.api.figures import Figure

    return str(Figure(value, "percent"))


def saved_line(name: str, own) -> str:
    """The message after he saves: his figure, or the published plan where he cleared it."""
    if own is None:
        return CLEARED.format(broker=name)
    return SAVED.format(broker=name, amount=_rupees(own))


def plan_line(name: str, read_on: str, line) -> str:
    """One kind's plan, in the signed pieces: the flat, then a cap, then a minimum and its
    limit where the plan has them, then the day it was read. Built here so the template
    only prints it (the layout computes nothing)."""
    from services.production.api import formatting

    kind = PLAN_KIND.format(kind=KIND_NAMES[line.kind])
    said = PLAN_LINE.format(broker=name, kind=kind, amount=_rupees(line.flat))
    if line.pct:
        said += PLAN_CAP.format(pct=_percent(line.pct))
    if line.minimum:
        said += PLAN_MIN.format(amount=_rupees(line.minimum))
        if line.min_pct:
            said += PLAN_MIN_LIMIT.format(pct=_percent(line.min_pct))
    return said + PLAN_TAIL.format(day=formatting.day(read_on))
