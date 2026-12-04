"""TICKET-1165: the stale review markers a template must not carry (rule 20's sweep, as a test).

PATTERNS is the whole list. To add a marker, add one line. Word markers are case-insensitive
and are read everywhere, Jinja and HTML comments included: a draft note in a comment is still a
draft note. The placeholder pattern finds anything in angle brackets on one line that is not an
HTML or SVG tag, with Jinja expressions and statements ({{ }}, {% %}) blanked first so that a
comparison such as ``a < b`` never trips it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import NamedTuple

# Every HTML and SVG element name. A fixed list rather than one derived from today's templates,
# so that a template using a new, real tag does not fail.
_TAG_NAMES = """
    a abbr address area article aside audio b base bdi bdo blockquote body br button canvas
    caption cite code col colgroup data datalist dd del details dfn dialog div dl dt em embed
    fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 head header hgroup hr html i iframe
    img input ins kbd label legend li link main map mark menu meta meter nav noscript object ol
    optgroup option output p param picture pre progress q rp rt ruby s samp script search section
    select slot small source span strong style sub summary sup table tbody td template textarea
    tfoot th thead time title tr track u ul var video wbr
    svg g defs symbol use path rect circle ellipse line polyline polygon text tspan textpath
    lineargradient radialgradient stop pattern clippath mask marker filter image foreignobject
    desc animate animatetransform
"""
TAGS = frozenset(_TAG_NAMES.split())

_TAG_NAME = re.compile(r"/?([A-Za-z][A-Za-z0-9-]*)(?=[\s/\x00]|$)")
_BLANK = "\x00"
_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)


def _not_a_tag(match: re.Match[str]) -> bool:
    inner = match.group(1)
    if inner.startswith(("!", "?")):  # <!-- comment -->, <!doctype>
        return False
    if inner.lstrip("/").startswith(_BLANK):  # <{{ tag }} ...>: a tag named by Jinja
        return False
    name = _TAG_NAME.match(inner)
    return not (name and name.group(1).lower() in TAGS)


class Marker(NamedTuple):
    name: str
    regex: re.Pattern[str]
    keep: Callable[[re.Match[str]], bool] | None = None  # None: every match is a marker
    outside_jinja: bool = False  # read with {{ }} and {% %} blanked


PATTERNS: list[Marker] = [
    Marker("pending D9", re.compile(r"\bpending\s+D9\b", re.IGNORECASE)),
    Marker("Draft pending", re.compile(r"\bdraft\s+pending\b", re.IGNORECASE)),
    Marker("GATE DRAFT", re.compile(r"\bgate\s+draft\b", re.IGNORECASE)),
    Marker("placeholder", re.compile(r"<([^<>{}\n]*)>"), _not_a_tag, outside_jinja=True),
]


def _blank_jinja(text: str) -> str:
    """Jinja expressions and statements blanked, newlines kept, so offsets and lines hold."""
    return _JINJA.sub(lambda m: re.sub(r"[^\n]", _BLANK, m.group(0)), text)


def scan(text: str, path: str) -> list[tuple[str, int, str]]:
    """Every stale marker in ``text``, as (path, line, the marker as written), in line order."""
    blanked = _blank_jinja(text)
    found = []
    for marker in PATTERNS:
        body = blanked if marker.outside_jinja else text
        for m in marker.regex.finditer(body):
            if marker.keep is None or marker.keep(m):
                line = body.count("\n", 0, m.start()) + 1
                found.append((m.start(), path, line, text[m.start() : m.end()]))
    return [(p, line, marker) for _, p, line, marker in sorted(found)]
