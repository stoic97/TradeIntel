"""TICKET-1202 gate 3: a trader-facing template cannot print a developer's text.

Reads template source, not a rendering (the rendered half is in
tests/unit/api/test_no_developer_text_1202.py). Two things fail:

* a ``{{ ... }}`` that prints a field the product stores as a code, raw: a setting name such
  as per_n_trips, or an adapter id. A field is added to ``CODED_FIELDS`` when one is found;
* a snake_case token, or the words inference / inferred / misfired, in the text a trader reads.

Not read, and why: admin*.html (the team's page, not his); Jinja comments and statements
(``{# #}``, ``{% %}``), which are never printed; tags and their attributes (ids, classes,
data-*, hrefs, names are not copy; aria-label, title, alt and placeholder values *are* read);
``<script>`` and ``<style>``; and the expression part of ``{{ }}``, whose variable names are
code by nature, so only its string literals are read, and not those inside a call's brackets
(a form field's name is an argument, not copy). Printing a trader's own file name or a
raw row of his is left alone: those are his words, not ours.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

TEMPLATES = Path("services/production/api/templates")
CODED_FIELDS = ("density_default_unit", "adapter_id", "adapter_version")
BANNED_WORDS = re.compile(r"inference|inferred|misfired", re.IGNORECASE)
SNAKE_CASE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
STATEMENT = re.compile(r"\{%.*?%\}", re.DOTALL)
PRINT = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
LITERAL = re.compile(r"""(?:"([^"]*)"|'([^']*)')""")
SEEN_ATTRIBUTE = re.compile(r"""\b(?:aria-label|title|alt|placeholder)=(?:"([^"]*)"|'([^']*)')""")


def trader_templates() -> list[Path]:
    return sorted(p for p in TEMPLATES.rglob("*.html") if not p.name.startswith("admin"))


def printed_code(source: str) -> list[str]:
    """Each ``{{ }}`` that prints a coded field with no word-making step in front of it."""
    source = COMMENT.sub("", source)
    return [e.strip() for e in PRINT.findall(source) if any(f in e for f in CODED_FIELDS)]


def _outside_calls(expression: str) -> str:
    """The expression with every parenthesised group taken out: a literal inside a call is an
    argument (a form field's name, a unit for ``Figure``), not what the expression prints."""
    while True:
        shorter = re.sub(r"\([^()]*\)", " ", expression)
        if shorter == expression:
            return expression
        expression = shorter


def read_text(source: str) -> str:
    """What a trader can read of a template: its text, its string literals and seen attributes."""
    source = COMMENT.sub(" ", source)
    source = re.sub(r"<(script|style)\b.*?</\1>", " ", source, flags=re.DOTALL)
    seen = [PRINT.sub(" ", STATEMENT.sub(" ", a or b)) for a, b in SEEN_ATTRIBUTE.findall(source)]
    source = STATEMENT.sub(" ", source)
    printed = [a or b for e in PRINT.findall(source) for a, b in LITERAL.findall(_outside_calls(e))]
    source = PRINT.sub(" ", source)
    source = re.sub(r"<[^>]+>", " ", source)
    return " ".join([source, *printed, *seen])


def developer_text(source: str) -> list[str]:
    text = read_text(source)
    return sorted(set(SNAKE_CASE.findall(text)) | {m.group(0).lower() for m in BANNED_WORDS.finditer(text)})


def test_the_guard_reads_the_templates_it_means_to():
    names = {p.name for p in trader_templates()}
    assert {"import_review.html", "home_signed_in.html", "unread.html"} <= names
    assert not any(n.startswith("admin") for n in names)


@pytest.mark.parametrize("path", trader_templates(), ids=lambda p: p.as_posix())
def test_no_trader_template_prints_a_coded_field_raw(path):
    assert printed_code(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", trader_templates(), ids=lambda p: p.as_posix())
def test_no_trader_template_says_a_developers_words(path):
    assert developer_text(path.read_text(encoding="utf-8")) == []


# ---- the guard itself: what it catches, and what it leaves alone

def test_it_catches_a_raw_setting_and_the_misfire_words():
    assert printed_code("<p>Unit: {{ imp.density_default_unit }}.</p>")
    assert developer_text("<p>The year inference misfired for per_n_trips.</p>") == [
        "inference", "misfired", "per_n_trips"]
    assert developer_text('<p>{{ "per_n_trips" if x else "day" }}</p>') == ["per_n_trips"]
    assert developer_text('<button aria-label="per_n_trips">x</button>') == ["per_n_trips"]
    assert developer_text('<p>{{ "row_no" if x }}</p>') == ["row_no"]


def test_it_leaves_code_that_is_not_copy_alone():
    ok = ('{# a note on per_n_trips and inference #}{% set row_no = 1 %}'
          '<td id="the_row" class="table__text" data-known="{{ p.record_finding|known }}">'
          '{{ row.row_no }} {{ f.original_name }}</td><style>.a_b{}</style>'
          '{{ field("Login id", "login_id") }}<svg aria-label="{{ reveal_days.title }} came"></svg>')
    assert printed_code(ok) == [] and developer_text(ok) == []
    assert printed_code("{{ imp.rows_in }} {{ imp.code_version|identifier }}") == []
