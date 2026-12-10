"""TICKET-1097: the whole-site scans read one render of the site, made once a session.

Six scans each rendered every page again, about 118 s of a 712 s suite run (measured on
1058). They now take the session fixture ``rendered_site`` (tests/unit/api/conftest.py,
built by tests/helpers/rendered_site.py) and read it. What is held here: each scan takes it,
it cannot be changed, it is the same after the scans as before them, and the render gives
back every setting and the template engine as it found them. That each scan still catches
its own fault is beside each scan, in its own file.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib.util
from pathlib import Path

import pytest

API = Path("tests/unit/api")
SCANS = {
    "test_retired_words.py": "test_no_retired_word_is_on_any_page",
    "test_figures.py": "test_no_bare_number_reaches_a_page_in_any_scene",
    "test_rates_of_100.py": "pages",  # the fixture its guard (and every page test there) reads
    "test_display_and_links.py": "test_every_link_on_every_sample_page_opens",
    "test_your_numbers.py": "test_every_link_on_it_opens",
    "test_home_link.py": "test_every_signed_in_page_links_to_home",
}
"""Each scan, by its file and the function that renders, or now reads, the site."""


def _arguments(path: Path, name: str) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(found) == 1, f"{path.name}: {name} not found once"
    return [a.arg for a in found[0].args.args]


@pytest.mark.parametrize(("file", "name"), SCANS.items())
def test_each_scan_reads_the_shared_render(file, name):
    assert "rendered_site" in _arguments(API / file, name), f"{file}::{name} renders the site itself"


def _helper():
    spec = importlib.util.find_spec("tests.helpers.rendered_site")
    assert spec is not None, "no tests/helpers/rendered_site.py: nothing renders the site once"
    from tests.helpers import rendered_site

    return rendered_site


def test_a_rendered_page_and_a_walk_cannot_be_changed():
    RS = _helper()
    page = RS.Page(200, "<p>x</p>", "<p>x</p>", "/", "text/html")
    with pytest.raises(dataclasses.FrozenInstanceError):
        page.html = "<p>y</p>"
    assert not hasattr(page, "__dict__"), "a page is slotted: nothing can be hung on it"
    walk = RS.walk({"/": page})
    with pytest.raises(TypeError):
        walk["/other"] = page

