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
import os
from pathlib import Path
from types import MappingProxyType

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
    found = [
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    assert len(found) == 1, f"{path.name}: {name} not found once"
    return [a.arg for a in found[0].args.args]


@pytest.mark.parametrize(("file", "name"), SCANS.items())
def test_each_scan_reads_the_shared_render(file, name):
    assert "rendered_site" in _arguments(API / file, name), (
        f"{file}::{name} renders the site itself"
    )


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


# ---------- the shared render itself ----------


def _walks(site):
    yield from (("scene " + name, pages) for name, pages in site.scenes.items())
    yield from (("sample", site.sample), ("numbers", site.numbers), ("home", site.home))


def test_the_shared_render_is_read_only_all_the_way_down(rendered_site):
    RS = _helper()
    assert isinstance(rendered_site.scenes, MappingProxyType)
    assert isinstance(rendered_site.percenter, RS.Page)
    for name, pages in _walks(rendered_site):
        assert isinstance(pages, MappingProxyType), name
        assert pages, f"{name}: the walk is empty"
        assert all(isinstance(page, RS.Page) for page in pages.values()), name
    with pytest.raises(dataclasses.FrozenInstanceError):
        rendered_site.sample = MappingProxyType({})


def test_it_holds_the_six_scenes_and_each_walk_its_scan_walked(rendered_site):
    assert list(rendered_site.scenes) == [
        "signed out",
        "signed up",
        "consented",
        "demo",
        "demo with a number",
        "small file",
    ]
    assert "/mirror" in rendered_site.scenes["demo"]
    assert rendered_site.percenter.status == 200
    assert "/sample" in rendered_site.sample
    assert "/numbers" in rendered_site.numbers
    assert "/journals" in rendered_site.home


def test_no_test_has_changed_it(rendered_site):
    """The same digest it had when it was made; the session's end checks again."""
    assert _helper().fingerprint_of(rendered_site) == rendered_site.fingerprint


def test_a_planted_page_makes_another_site_and_leaves_this_one(rendered_site):
    RS = _helper()
    before = rendered_site.fingerprint
    planted = rendered_site.with_page("sample", "/sample", RS.Page(500, "", ""))
    assert planted.sample["/sample"].status == 500
    assert rendered_site.sample["/sample"].status != 500
    assert RS.fingerprint_of(rendered_site) == before


def test_only_the_scenes_carry_marks_and_the_html_has_none(rendered_site):
    RS = _helper()
    for name, pages in _walks(rendered_site):
        for path, page in pages.items():
            assert RS.OPEN not in page.html and RS.CLOSE not in page.html, f"{name} {path}"
            if not name.startswith("scene "):
                assert page.marked == page.html, f"{name} {path}"
    marked = [
        p for pages in rendered_site.scenes.values() for p in pages.values() if p.marked != p.html
    ]
    assert marked, "no scene page was rendered with its numbers marked"


# ---------- what the render gives back ----------


def _compiled_with_finalize(template) -> bool:
    """Jinja compiles a finalize into the template's code; a call to it names it."""
    codes = [template.root_render_func.__code__]
    codes += [block.__code__ for block in template.blocks.values()]
    seen = []
    while codes:
        code = codes.pop()
        seen.append(code)
        codes += [c for c in code.co_consts if hasattr(c, "co_names")]
    return any("finalize" in code.co_names for code in seen)


def test_the_render_gives_the_template_engine_back_unmarked(rendered_site):
    from services.production.api.app import TEMPLATES

    env = TEMPLATES.env
    assert env.finalize is None
    for name in ("layout.html", "_components.html"):
        assert not _compiled_with_finalize(env.get_template(name)), name
    for template in list(env.cache.values()):
        assert not _compiled_with_finalize(template), template.name


def test_the_check_on_the_template_engine_sees_a_marked_template():
    from services.production.api.app import TEMPLATES

    RS = _helper()
    with RS.numbers_marked():
        assert _compiled_with_finalize(TEMPLATES.env.get_template("layout.html"))
    assert not _compiled_with_finalize(TEMPLATES.env.get_template("layout.html"))


SETTINGS = ("SCOPE_SECRET_KEY", "SCOPE_FILE_KEY", "SCOPE_PRODUCTION", "ADMIN_LOGIN_IDS")


def _what_is_set():
    from alembic import command

    from services.production.accounts import auth
    from services.production.api import app as app_module
    from services.production.api import limits

    return (
        {k: os.environ.get(k) for k in SETTINGS},
        auth._hasher,
        app_module.code_version,
        command.upgrade,
        limits.shutil.disk_usage("anywhere"),
    )


def test_the_render_sets_what_each_test_gets_and_gives_it_back(rendered_site, tmp_path):
    """The suite's scope_environment is in place for this test: the render's own settings
    match it, on a folder of the render's own, and are gone again afterwards."""
    RS = _helper()
    each_test = _what_is_set()
    each_test_db = os.environ["SCOPE_DB"]
    with RS.environment(tmp_path / "render"):
        assert _what_is_set() == each_test
        assert os.environ["SCOPE_DB"] == f"sqlite:///{tmp_path / 'render' / 'scope.db'}"
        assert os.environ["SCOPE_FILES"] == str(tmp_path / "render" / "files")
    assert _what_is_set() == each_test
    assert os.environ["SCOPE_DB"] == each_test_db
