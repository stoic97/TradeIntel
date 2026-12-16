"""Addresses for the app's stylesheets and scripts, versioned by their contents.

A page links ``/static/css/app.css?v=<hash>``, the hash taken from the file's own bytes. A
changed file gets a new address, so a browser cannot keep last deploy's copy and draw this
deploy's pages without their styles; an unchanged file keeps its address and stays cached.
Read once per process: the files only change with a deploy, which restarts it.
"""

from __future__ import annotations

import hashlib
from functools import cache
from pathlib import Path

STATIC = Path(__file__).parent / "static"


@cache
def asset(path: str) -> str:
    """``css/app.css`` -> ``/static/css/app.css?v=<first 10 hex of its sha256>``. A path that
    is not a file raises, so a mistyped link fails its page's test rather than 404 in a browser."""
    data = (STATIC / path).read_bytes()
    return f"/static/{path}?v={hashlib.sha256(data).hexdigest()[:10]}"


PAGES = "css/pages"


def page_stylesheets(static: Path = STATIC) -> tuple[str, ...]:
    """Every ``.css`` file directly in ``static/css/pages/``, in name order, as
    ``css/pages/<name>``.

    A page's or a feature's own styles are a file there, so a new one is served without a line
    added to any shared file; the layout links them after app.css (the top of app.css says how)."""
    folder = static / PAGES
    return tuple(
        f"{PAGES}/{p.name}"
        for p in sorted(folder.glob("*.css"), key=lambda p: p.name)
        if p.is_file()
    )


def register(env) -> None:
    env.globals["asset"] = asset
    env.globals["page_stylesheets"] = page_stylesheets()  # read once, here, when the app starts
