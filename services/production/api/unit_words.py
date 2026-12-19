"""A page that counts says its record's unit (``ctr.adapters.units``), in one place.

Every page that counts a record's lines says "trades", in a template's own words or a
figure's noun. On a record whose lines are trades that is right, and nothing here runs. On a
record whose lines are contract-days (Dhan's Global Transactions), ``page`` hands the
rendered page to ``say``, which writes the unit's noun wherever the page said "trade" or
"trades" as a noun, and puts the unit's line once at the top, where the layout leaves its
mark. So no template carries a second wording, and a page added later says the unit too.

What is never touched: markup, links and every attribute but the ones a reader hears or sees
(``aria-label``, ``title``, ``alt``); scripts and styles; "Trade History" (the name of
Dhan's other file); "trade-level"; "trade" as a verb ("you trade", "didn't trade"); and
anything inside an element marked ``data-unit-keep``.
"""

from __future__ import annotations

import re

from markupsafe import Markup, escape

from services.production.ctr.adapters.units import Unit

MARK = "<!--unit-line-->"
"""Where the layout puts the unit's line (layout.html). Written only on a page whose record
isn't counted in trades, so every other page is byte for byte as before."""

LEFT_OUT = 'data-state="single-trades"'
"""A figure left out because it needs single trades (``scope_facts._state``): the page says why
with the unit's line, even where it counts nothing else."""

COUNTING_PAGES = (
    "scope/",
    "home_signed_in.html",
    "numbers.html",
    "charges.html",
    "import_review.html",
    "calculating.html",
    "reveal.html",
    "factors.html",
    "eligibility.html",
    "journal",
)
"""The pages that count a record's lines, by template name (a prefix): the report, its facts,
days and trade lists, the numbers, the charges, the reading of a file, and the Journals.
Upload, connect, consent, rules and account pages describe files and settings, not counts."""

_TOKEN = re.compile(r"(<!--.*?-->|<[^>]*>)", re.DOTALL)
_WORD = re.compile(r"(?<![\w-])([Tt]rades?)(?![\w-])(?!\s+[Hh]istory)")
_LAST_WORD = re.compile(r"([A-Za-z']+)\s+$")
_VERB_BEFORE = frozenset(
    {
        "you",
        "we",
        "they",
        "he",
        "she",
        "i",
        "to",
        "can",
        "can't",
        "will",
        "won't",
        "would",
        "do",
        "does",
        "did",
        "didn't",
        "don't",
        "doesn't",
    }
)
"""A word before "trade" that makes it a verb: "you trade", "didn't trade"."""
_VERB_BEFORE_ONE = frozenset({"not"})
"""Only before the singular: "not trade" is a verb, "positions, not trades" a noun."""
_HEARD = re.compile(r'(\s(?:aria-label|title|alt)=")([^"]*)(")')
_RAW = frozenset({"script", "style"})
_TAG_NAME = re.compile(r"</?\s*([A-Za-z][\w-]*)")


def counts(name: str) -> bool:
    """Whether the page by this template name counts a record's lines."""
    return name.startswith(COUNTING_PAGES)


def _noun(match: re.Match[str], text: str, unit: Unit) -> str:
    word = match.group(1)
    before = _LAST_WORD.search(text, 0, match.start())
    said_before = before.group(1).lower() if before else ""
    plural = word.lower() == "trades"
    if said_before in _VERB_BEFORE or (not plural and said_before in _VERB_BEFORE_ONE):
        return word
    noun = unit.many if plural else unit.one
    return noun[0].upper() + noun[1:] if word[0] == "T" else noun


def _said(text: str, unit: Unit) -> tuple[str, int]:
    n = 0

    def one(match: re.Match[str]) -> str:
        nonlocal n
        said = _noun(match, text, unit)
        n += said != match.group(1)
        return said

    return _WORD.sub(one, text), n


def say(html: str, unit: Unit) -> str:
    """The rendered page with the unit's noun where it said "trade(s)", and the unit's line
    at the layout's mark when the page counts anything. A unit of single trades: unchanged."""
    if unit.single_trades:
        return html
    out: list[str] = []
    changed = 0
    raw: str | None = None  # inside a script or style
    keep: list[str] = []  # the tag names open since an element marked data-unit-keep
    for part in _TOKEN.split(html):
        if not part:
            continue
        if part.startswith("<!--"):
            out.append(part)
            continue
        if part.startswith("<"):
            name_match = _TAG_NAME.match(part)
            name = name_match.group(1).lower() if name_match else ""
            closing = part.startswith("</")
            if raw is not None:
                if closing and name == raw:
                    raw = None
                out.append(part)
                continue
            if keep:
                if closing:
                    keep.pop()
                elif not part.endswith("/>") and name not in _VOID:
                    keep.append(name)
                out.append(part)
                continue
            if not closing and "data-unit-keep" in part and name not in _VOID:
                keep.append(name)
                out.append(part)
                continue
            if not closing and name in _RAW:
                raw = name
            tag, n = _heard(part, unit)
            changed += n
            out.append(tag)
            continue
        if raw is not None or keep:
            out.append(part)
            continue
        text, n = _said(part, unit)
        changed += n
        out.append(text)
    page = "".join(out)
    said_why = changed or LEFT_OUT in page
    line = Markup('<p class="demo-line unit-line" role="note" data-unit-keep>{}</p>').format(
        escape(unit.line)
    )
    return page.replace(MARK, str(line) if said_why else "", 1)


def _heard(tag: str, unit: Unit) -> tuple[str, int]:
    n = 0

    def one(match: re.Match[str]) -> str:
        nonlocal n
        text, k = _said(match.group(2), unit)
        n += k
        return match.group(1) + text + match.group(3)

    return _HEARD.sub(one, tag), n


_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
