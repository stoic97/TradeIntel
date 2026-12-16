"""TICKET-1202: the reading layer never imports the page layer.

``services/production/ctr`` reads a file into trades; ``services/production/api`` draws pages
from them. A page may call the reader, never the other way round, or a page module's import
cost and its own imports land inside the intake. Read with ``ast``, so a comment or a string
that names the api is not an import, and a relative import that reaches it is.
"""

from __future__ import annotations

import ast
from pathlib import Path

PRODUCTION = Path("services/production")
CTR = PRODUCTION / "ctr"
API = "services.production.api"


def module_of(path: Path) -> list[str]:
    """The dotted package a file sits in, for resolving its relative imports."""
    return list(path.with_suffix("").parts[:-1])


def reaches_api(source: str, package: list[str]) -> list[str]:
    """Every import in ``source`` that names the api, as written."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name == API or a.name.startswith(API + ".")]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                keep = package[: len(package) - (node.level - 1)]
                base = ".".join([*keep, *([node.module] if node.module else [])])
            if base == API or base.startswith(API + "."):
                found.append(f"from {base} import ...")
            elif base == "services.production" and any(a.name == "api" for a in node.names):
                found.append("from services.production import api")
    return found


def test_it_reads_the_files_it_means_to():
    names = {p.name for p in CTR.rglob("*.py")}
    assert {"persist.py", "pipeline.py", "dhan_tradebook.py"} <= names


def test_no_file_under_ctr_imports_the_api():
    leaks = {
        p.as_posix(): hit
        for p in sorted(CTR.rglob("*.py"))
        if (hit := reaches_api(p.read_text(encoding="utf-8"), module_of(p)))
    }
    assert leaks == {}


def test_the_guard_catches_every_way_of_importing_it():
    here = ["services", "production", "ctr", "intake"]
    assert reaches_api("from services.production.api import row_words", here)
    assert reaches_api("import services.production.api.row_words", here)
    assert reaches_api("from services.production import api", here)
    assert reaches_api("from ...api import row_words", here)
    assert reaches_api("from ...api.row_words import plain", here)


def test_the_guard_leaves_the_rest_alone():
    here = ["services", "production", "ctr", "intake"]
    ok = (
        "from services.production.db import models\nfrom . import pipeline\n"
        "from ..adapters import filemap\nfrom services.production import demo\n"
        '# from services.production.api import row_words\nX = "services.production.api"\n'
    )
    assert reaches_api(ok, here) == []
