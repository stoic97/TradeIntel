"""Counted facts, rendered as prose (PRD 7.3).

The register, in the PRD's words: the quiet colleague who keeps the ledger. Neither
congratulatory nor scolding, and never surprised.

Every sentence here is a counted fact. Comparison to his own baseline is allowed
because the baseline is also counted; comparison to anyone else is not, because v1
has no population. Nothing names a cause, grades, praises, scolds or suggests.

Why this is templating rather than a language model: PRD 7.5 and the Manual both
require every number in the prose to resolve to a field, and the thesis reserves
narration for promoted Findings. A model that writes 'your size crept up' when the
field says the median was unchanged has invented something, and there is no way to
test that it will not. These sentences can only say what the facts contain.

Small numbers are words and large ones are figures, which is ordinary English and
also keeps a sentence from reading like a spreadsheet: 'Six trades, net -Rs 8,000'.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, cast

from markupsafe import Markup, escape

from services.production.api import formatting
from services.production.ctr.adapters import units

WORDS = {
    0: "No",
    1: "One",
    2: "Two",
    3: "Three",
    4: "Four",
    5: "Five",
    6: "Six",
    7: "Seven",
    8: "Eight",
    9: "Nine",
    10: "Ten",
    11: "Eleven",
    12: "Twelve",
}


def _count(n: int, *, capital: bool = True) -> str:
    """Small numbers as words. Anything past twelve is a figure."""
    if n in WORDS:
        word = WORDS[n]
        return word if capital else word.lower()
    return str(n)


def _lots(value: Decimal) -> str:
    """A day's average lots to one decimal place, half up (``formatting.lots``)."""
    return formatting.lots(value)


def _usual(value: Decimal) -> str:
    """His usual size as every page writes it (``formatting.usual_size``): 1 on Home is 1 here."""
    return formatting.usual_size(value)


def _plural(n: Decimal | int, word: str) -> str:
    return word if Decimal(str(n)) == 1 else word + "s"


def _rupees(amount: str | Decimal) -> str:
    """As every other page writes a total, so one day can't read as two figures (TICKET-858)."""
    return formatting.rupees(Decimal(str(amount)))


def _clock(hour: int) -> str:
    return f"{hour:02d}:00"


def _date(iso: str) -> str:
    return formatting.day(iso)


def _later(days: int) -> str:
    return "the next day" if days == 1 else f"{days} days later"


def _held_span(held: dict[str, Any]) -> str:
    return (
        f"opened on {_date(held['opened'])}, closed on {_date(held['closed'])}, "
        f"{_later(held['days'])}"
    )


def _held_sentence(held: dict[str, Any]) -> str:
    """Held trades on a day with other trades. Facts stored before this have no held key."""
    if held["count"] == 1:
        return f" One was held past the day: {_held_span(held)}."
    return (
        f" {_count(held['count'])} were held past the day. The longest opened on "
        f"{_date(held['opened'])} and closed on {_date(held['closed'])}, "
        f"{_later(held['days'])}."
    )


def _what_happened(facts: dict[str, Any]) -> str:
    trades = facts["trades"]
    count = trades["count"]
    net = _rupees(trades["net"])
    held = facts.get("held")
    only_trade_held = bool(held) and count == 1

    when = ""
    if only_trade_held:
        when = f", held past the day: {_held_span(cast(dict[str, Any], held))}"  # held is set
    elif trades["first_hour"] is not None:
        if trades["all_before_noon"]:
            when = ", all before noon"
        elif trades["first_hour"] != trades["last_hour"]:
            when = f", between {_clock(trades['first_hour'])} and {_clock(trades['last_hour'])}"

    outcome = ""
    if trades["wins"] or trades["losses"]:
        groups = [
            ("closed up", trades["wins"]),
            ("closed down", trades["losses"]),
            ("finished level", trades["scratches"]),
        ]
        present = [(phrase, n) for phrase, n in groups if n]
        if len(present) == 1:
            # One outcome covering the whole period would otherwise print the same
            # number in two consecutive sentences -- "Eight trades, all before noon.
            # Net -12,000. Eight closed down." Saying "All eight" makes the second
            # sentence a fact about the first rather than a repetition of it. Two is
            # "Both", as anyone would say it; "All two" is not English.
            phrase, n = present[0]
            if n == 1:
                outcome = f" It {phrase}."
            elif n == 2:
                outcome = f" Both {phrase}."
            else:
                outcome = f" All {_count(n, capital=False)} {phrase}."
        else:
            parts = [f"{_count(n, capital=False)} {phrase}" for phrase, n in present]
            outcome = " " + ", ".join(parts).capitalize() + "."

    word = units.noun(count)  # a line of his record, in its unit (ctr.adapters.units)
    extra = _held_sentence(held) if held and not only_trade_held else ""
    return f"{_count(count)} {word}{when}. Net {net}.{outcome}{extra}"


def _the_behaviour(facts: dict[str, Any]) -> str:
    after = facts["after_two_straight_losses"]
    if not after["today"]:
        return ""
    count = after["today"]
    were = "was" if count == 1 else "were"
    them = "it" if count == 1 else "them"
    days = after["days_it_happened"]
    total = after["your_trading_days"]
    # The baseline is across his whole history, and the sentence has to say so --
    # the same figure appears in every Journal, and without "across everything you
    # have uploaded" a trader reading two of them takes it for today's number.
    return (
        f"{_count(count)} {were} opened when the two trades before {them} had both "
        f"closed at a loss. Across everything you have uploaded that has happened "
        f"on {_count(days, capital=False)} of the {_count(total, capital=False)} "
        f"{_plural(total, 'day')} you closed a same-day trade."
    )


def _against_normal(facts: dict[str, Any]) -> str:
    against = facts["against_your_normal"]
    normal = Decimal(against["your_normal_day"])
    lots_today = Decimal(against["lots_today"])
    lots_usually = Decimal(against["lots_usually"])

    today = Decimal(str(against["trades_today"]))
    # A median of 4.5 is a real figure but "4.5 trades" is not how anyone speaks.
    # A fractional normal day is read aloud as the two counts it sits between.
    floor = int(normal)
    normal_text = f"{floor:g}" if normal == floor else f"{floor} or {floor + 1}"
    # Only worth a sentence when the day was not a normal one. "Four trades against
    # your normal day of four and a half" tells him nothing, and eight Journals all
    # carrying it turns the comparison into wallpaper.
    sentence = ""
    if normal > 0 and abs(today - normal) / normal >= Decimal("0.4"):
        direction = "more than" if today > normal else "fewer than"
        sentence = (
            f"That is {direction} your normal day of {normal_text} {_plural(normal, 'trade')}."
        )

    # Size is only worth a sentence when it actually moved. Comparing 1.0 to 1.075
    # and calling it a change is noise dressed as an observation.
    today_lots = _lots(lots_today)
    usual_lots = _usual(lots_usually)
    # Within a tenth of a lot is not a change in size, whatever the raw averages
    # say. "1.0 against your usual 1.1" invites him to read a difference that is an
    # artefact of two round numbers and an odd lot.
    # A day with no option trade has no size to compare (TICKET-797), and a record with no
    # same-day option trade has no usual size to compare it with.
    if lots_today > 0 and lots_usually > 0 and abs(lots_today - lots_usually) >= Decimal("0.2"):
        sentence += (
            f" Your average size was {today_lots} "
            f"{_plural(Decimal(today_lots), 'lot')} against your usual {usual_lots}."
        )
    return sentence.strip()


GROSS = "Every figure here is gross: your export carries no charges."


def day_lines(facts: dict[str, Any], *, gross: bool | None = None) -> list[str]:
    """A Journal day's own lines, beside the day page's shape and sentence: the trade count and,
    where his file has no charges, the gross line. The shape's sentence says how far up, how far
    down and how it finished, so the paragraphs ``render`` writes for a period are not repeated
    on a day. A trade held past the day keeps its sentence: the dates it was held across are on
    no other line of the day."""
    count = facts["trades"]["count"]
    held = facts.get("held")
    if held and count == 1:
        first = f"One {units.noun(1)}, held past the day: {_held_span(held)}."
    else:
        first = f"{_count(count)} {units.noun(count)}."
        if held:
            first += _held_sentence(held)
    lines = [first]
    if _gross(facts, gross):
        lines.append(GROSS)
    return lines


def _gross(facts: dict[str, Any], gross: bool | None) -> bool:
    """Whether the gross line is said: as the caller rules (the page that knows which trades
    carry charges), else as his file says."""
    return not facts["fees_available"] if gross is None else gross


def render(facts: dict[str, Any], *, gross: bool | None = None) -> str:
    """One Journal, as paragraphs. Empty sections produce nothing, not a placeholder."""
    # The day-shape sentence sits with the count it qualifies. Placed after the
    # behaviour paragraph, "That is against a normal day" reads as a comment on the
    # trades after losses rather than on the day -- the referent is whatever
    # preceded it, and a trader reads in order.
    opener = _what_happened(facts)
    shape = _against_normal(facts)
    if shape:
        opener = f"{opener} {shape}"

    paragraphs = [opener, _the_behaviour(facts)]
    body = "\n\n".join(p for p in paragraphs if p)

    # The charges note is a property of his FILE, not of this day. Said once, at the
    # foot, rather than inside every figure in every Journal he will ever read.
    if _gross(facts, gross):
        body += "\n\n" + GROSS
    return body


def render_marked(facts: dict[str, Any], *, gross: bool | None = None) -> list[Markup]:
    """``render``'s paragraphs for a page: the words are ``render``'s, escaped, and the one rupee
    figure in them, the net, is marked as a figure so its sign cannot be parted from its digits."""
    net = Decimal(str(facts["trades"]["net"]))
    plain = _rupees(net)
    marked = formatting.figure_whole(net)
    spoken = f"Net {plain}."
    paragraphs = []
    for para in (p.strip() for p in render(facts, gross=gross).split("\n\n")):
        if not para:
            continue
        if spoken in para:
            before, _, after = para.partition(spoken)
            paragraphs.append(
                escape(before) + Markup("Net ") + marked + Markup(".") + escape(after)
            )
        else:
            paragraphs.append(escape(para))
    return paragraphs
