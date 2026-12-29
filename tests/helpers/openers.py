"""A page's "How it's worked ›" openers, read out of its HTML for the tests that hold them.

An opener is a ``<details class="fx …">`` element. Its panel may hold a details element of its
own (the five marks' words do), so the openers are found by counting details tags, never by one
regular expression.
"""

from __future__ import annotations

import html as htmllib
import re

_TAG = re.compile(r"<(/?)details\b([^>]*)>", re.IGNORECASE)
_OPENER = re.compile(r'\bclass="fx\b')


def main_of(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def split(page: str) -> tuple[list[str], str]:
    """The page's openers, each whole, and the page with every opener taken out."""
    found: list[str] = []
    rest: list[str] = []
    depth, start, kept_to = 0, 0, 0
    for m in _TAG.finditer(page):
        closing, attrs = m.group(1) == "/", m.group(2)
        if depth == 0 and not closing and _OPENER.search(attrs):
            rest.append(page[kept_to : m.start()])
            start, depth = m.start(), 1
        elif depth and not closing:
            depth += 1
        elif depth and closing:
            depth -= 1
            if depth == 0:
                found.append(page[start : m.end()])
                kept_to = m.end()
    rest.append(page[kept_to:])
    assert depth == 0, "an opener is never closed"
    return found, "".join(rest)


def said(html: str) -> str:
    """The words a reader sees, with an inline figure or link closed up against its sentence."""
    html = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", html, flags=re.DOTALL)
    text = htmllib.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))
    return re.sub(r" ([,.;:])", r"\1", text)
