"""Repo guard (TICKET-1304): a count printed by a template says its record's unit.

A record read from Dhan's Global Transactions file counts contract-days, not trades
(``ctr.adapters.units``). Nothing rewrites a rendered page, so each template says the noun
itself: ``unit_noun(n)`` ("trade" or "trades", "contract-day" or "contract-days"), or a
``Figure`` whose noun is ``unit_noun()``. This fails when a template writes "trade" or
"trades" itself beside a count: after a ``|count`` figure, as a figure's noun, or as the
singular-or-plural choice. A Python sentence builder is held to the same.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

API = Path("services/production/api")
TEMPLATES = sorted((API / "templates").rglob("*.html"))
BUILDERS = sorted([*API.glob("*.py"), *Path("services/production/journal").glob("*.py")])

AFTER_A_COUNT = re.compile(
    r"\|count\b[^}]*\}\}(?:\s*</[a-z]+>)*\s*(?:[A-Za-z-]+\s+)?[Tt]rades?\b(?![\w-])"
)
"""``{{ Figure(n, ...)|count }}</span> trades``: the count, then the word written by hand."""
FIGURE_NOUN = re.compile(r"""Figure\((?:[^()]|\([^()]*\))*?,\s*["']trades["']""")
"""``Figure(n, "trades")``: a counted figure whose noun is fixed."""
ONE_OR_MANY = re.compile(r"""["']trades?\b[^"'{}]*["']\s+if\b|\belse\s+["']trades?\b""")
"""``"trade" if n == 1 else "trades"``, or ``"trade is" if n == 1 else "trades are"``: the
noun after a count chosen by hand."""
PATTERNS = (AFTER_A_COUNT, FIGURE_NOUN, ONE_OR_MANY)


def _offences(text: str, patterns=PATTERNS) -> list[str]:
    return [m.group(0) for p in patterns for m in p.finditer(text)]


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: str(p.relative_to(API)))
def test_no_template_prints_trades_beside_a_count_without_the_unit(path):
    assert not _offences(path.read_text(encoding="utf-8")), path


@pytest.mark.parametrize("path", BUILDERS, ids=lambda p: p.name)
def test_no_sentence_builder_fixes_the_noun_of_a_count(path):
    assert not _offences(path.read_text(encoding="utf-8"), (FIGURE_NOUN, ONE_OR_MANY)), path


@pytest.mark.parametrize(
    "written",
    [
        '<span class="num">{{ Figure(n, unit_noun())|count }}</span> trades.',
        "{{ Figure(n, unit_noun())|count }} same-day trades came to",
        '{{ Figure(n, "trades")|count }}',
        '{{ "trade" if n == 1 else "trades" }}',
        '{{ "trade is" if n == 1 else "trades are" }} left out',
        "f\"{n} {'trade' if n == 1 else 'trades'}\"",
    ],
)
def test_the_guard_sees_a_count_said_in_trades(written):
    assert _offences(written), written


@pytest.mark.parametrize(
    "written",
    [
        '<span class="num">{{ Figure(n, unit_noun())|count }}</span> {{ unit_noun(n) }}.',
        "{{ Figure(n, units.noun()) }}",
        "<h2>The trades behind this</h2>",
        '{{ Figure(n, "rows")|count }} rows read',
        '{{ unit_noun(1) ~ " is" if n == 1 else unit_noun() ~ " are" }} left out',
    ],
)
def test_the_guard_leaves_the_unit_noun_alone(written):
    assert not _offences(written), written
