"""TICKET-1329: a template cannot add a file input with its own list of what it takes.

A phone's file picker greys out a file whose media type the input does not name, so every
file input names the one shared list (``file_accept``, set in
services/production/api/file_accept.py). A file input written with its own ``accept``, or none,
fails here rather than on a trader's phone. Reads template source, admin pages included.
"""

from __future__ import annotations

import re
from pathlib import Path

TEMPLATES = Path("services/production/api/templates")
SHARED = 'accept="{{ file_accept }}"'
FILE_INPUT = re.compile(r"<input\b[^>]*\btype=[\"']file[\"'][^>]*>", re.DOTALL)


def offenders(source: str) -> list[str]:
    return [tag for tag in FILE_INPUT.findall(source) if SHARED not in tag]


def test_every_file_input_names_the_shared_list():
    found = {
        str(path): offenders(path.read_text(encoding="utf-8"))
        for path in sorted(TEMPLATES.rglob("*.html"))
    }
    bad = {path: tags for path, tags in found.items() if tags}
    assert not bad, f"file inputs without {SHARED}: {bad}"


def test_the_guard_sees_a_file_input_without_it():
    assert offenders('<input type="file" name="file" accept=".csv">')
    assert offenders("<input class='x' type='file' name='file'>")
    assert not offenders('<input type="file" name="file" accept="{{ file_accept }}" required>')
