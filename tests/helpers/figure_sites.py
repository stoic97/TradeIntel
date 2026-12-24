"""Every place a trader-facing figure is made: a ``Figure(...)`` in a template or in Python.

A site is ``<path>::<first argument as written>``, e.g. ``.../math.html::strike.rate_percent``.
The register names figures by those expressions, so a page that prints a new one is seen.
Plain text reading, no import of the code it reads. ``python -m tests.helpers.figure_sites``
prints the coverage.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path("services")
CALL = re.compile(r"\bFigure\(")


def _first_argument(text: str, start: int) -> str:
    """The text of a call's first argument, from just after its opening bracket."""
    depth, quote, out = 1, None, []
    i = start
    while i < len(text):
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
            out.append(c)
        elif c in "([{":
            depth += 1
            out.append(c)
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                break
            out.append(c)
        elif c == "," and depth == 1:
            break
        else:
            out.append(c)
        i += 1
    return " ".join("".join(out).split())


def sites(root: Path = ROOT) -> dict[str, str]:
    """site id -> the path it is in, for every Figure( under ``root``."""
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        for call in CALL.finditer(text):
            found[f"{path.as_posix()}::{_first_argument(text, call.end())}"] = path.as_posix()
    for path in sorted(root.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Figure"
                and node.args
            ):
                shown = " ".join((ast.get_source_segment(text, node.args[0]) or "?").split())
                found[f"{path.as_posix()}::{shown}"] = path.as_posix()
    return found


def expression(site: str) -> str:
    return site.split("::", 1)[1]


if __name__ == "__main__":
    from services.production.api import figure_register as register

    every = sites()
    left = sorted(s for s in every if not register.keys_for(s))
    print(f"{len(every) - len(left)} of {len(every)} registered; {len(left)} left")
    print("\n".join(left))
