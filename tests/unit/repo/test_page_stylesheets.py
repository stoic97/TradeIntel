"""TICKET-1046: page styles in one file per page, so two PRs never add at the same line of app.css.

The ruling in the ticket's one comment (24 Nov): the layout serves every file in a folder, in name
order, not a list kept in one place; the folder is read once at startup, not per request, and the
top of app.css says so. The guard fails when a diff adds lines at the end of app.css; there is no
size ceiling. components.css stays byte for byte, and no script is added.

The kit's sheets and app.css keep their order (fonts, tokens, components, motion, app). Every file
of static/css/ in name order would put app.css first, so the page files live in static/css/pages/
and are served after app.css.
"""
from __future__ import annotations

import difflib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from services.production.api import static_assets
from tests.helpers.layout import PLAIN, render

ROOT = Path(__file__).resolve().parents[3]
CSS = ROOT / "services" / "production" / "api" / "static" / "css"
PAGES = CSS / "pages"
APP_CSS = "services/production/api/static/css/app.css"
COMPONENTS_CSS = "services/production/api/static/css/components.css"

# The order every page had before this ticket; it stays first and in this order.
SHARED = ["/static/css/fonts.css", "/static/css/tokens.css", "/static/css/components.css",
          "/static/css/motion.css", "/static/css/app.css"]


def linked_sheets(html: str) -> list[str]:
    return [h.split("?")[0] for h in re.findall(r'<link rel="stylesheet" href="([^"]+)">', html)]


def page_stylesheets():
    found = getattr(static_assets, "page_stylesheets", None)
    assert found is not None, "static_assets has no page_stylesheets: nothing reads the folder"
    return found


# ---------- Gate 1: a page's styles in its own file, served without a shared line ----------


def test_the_layout_serves_every_page_file_in_name_order_after_the_shared_sheets():
    on_disk = sorted(p.name for p in PAGES.glob("*.css"))
    assert on_disk, "no page stylesheet in static/css/pages/"
    assert linked_sheets(render(PLAIN)) == SHARED + [f"/static/css/pages/{n}" for n in on_disk]


def test_a_new_file_in_the_folder_is_served_with_no_list_to_edit(tmp_path):
    pages = tmp_path / "css" / "pages"
    (pages / "deeper").mkdir(parents=True)
    for name in ("journal.css", "admin.css", "notes.txt", "deeper/x.css"):
        (pages / name).write_text("p {}\n", encoding="utf-8")
    assert page_stylesheets()(tmp_path) == ("css/pages/admin.css", "css/pages/journal.css")


def test_the_folder_is_read_once_at_startup_not_per_request():
    """The layout gets a fixed tuple when the templates are set up, not a function it calls."""
    from services.production.api.app import TEMPLATES

    served = TEMPLATES.env.globals.get("page_stylesheets")
    assert isinstance(served, tuple), served
    assert served == page_stylesheets()()


def test_the_top_of_app_css_says_how_page_files_are_served():
    top = (CSS / "app.css").read_text(encoding="utf-8").split("*/", 1)[0]
    for words in ("css/pages/", "name order", "once at startup", "end of this file"):
        assert words in top, words


# ---------- Gate 2: what moved out is owned by its page ----------


def test_the_admin_pages_rules_live_in_their_own_file():
    """Moved out of app.css: /admin is the only page that draws these classes."""
    assert (PAGES / "admin.css").is_file(), "no static/css/pages/admin.css"
    admin = (PAGES / "admin.css").read_text(encoding="utf-8")
    app = (CSS / "app.css").read_text(encoding="utf-8")
    assert ".screen.screen--admin { max-width: none; }" in admin
    assert ".admin__" in admin
    assert not re.search(r"\.admin\b|\.admin__|screen--admin", app)


# ---------- Gate 3: components.css byte for byte, no script ----------


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)


# What to fetch when the checkout cannot find where the branch left main: main itself, then the
# rest of a shallow clone's history. A fetch that fails is reported, never skipped.
FETCHES = (("fetch", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main"),
           ("fetch", "--no-tags", "--unshallow", "origin", "+refs/heads/main:refs/remotes/origin/main"))


def _where_this_branch_left_main() -> str:
    """The commit where this branch left origin/main. Never skips: a guard that could not read
    main has not checked anything, so it fetches what it needs and fails if it still can't."""
    tried = []
    for fetch in (None, *FETCHES):
        if fetch:
            got = _git(*fetch)
            tried.append(f"git {' '.join(fetch)} -> exit {got.returncode}: "
                         f"{got.stderr.decode(errors='replace').strip()[:200]}")
        base = _git("merge-base", "HEAD", "origin/main")
        if base.returncode == 0:
            return base.stdout.decode().strip()
    pytest.fail("Could not find where this branch left origin/main, so app.css and components.css "
                "were NOT checked against main. Tried:\n" + "\n".join(tried))


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name, encoding="utf-8")
    for args in (("add", name), ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                 "commit", "-q", "-m", name)):
        assert subprocess.run(["git", *args], cwd=repo, capture_output=True, check=False).returncode == 0, args


def _outcome_in(repo: Path, monkeypatch):
    """What the branch-point lookup does when the checkout is `repo`: a sha, or the exception."""
    monkeypatch.setattr(sys.modules[__name__], "ROOT", repo)
    try:
        return _where_this_branch_left_main()
    except (pytest.fail.Exception, pytest.skip.Exception) as exc:
        return exc


def test_a_checkout_with_no_main_to_read_fails_the_guard_rather_than_skipping(tmp_path, monkeypatch):
    """A check that cannot find main has not checked: it fails, and says why, never skips."""
    repo = tmp_path / "no-remote"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    _commit(repo, "a.txt")
    outcome = _outcome_in(repo, monkeypatch)
    assert type(outcome) is pytest.fail.Exception, f"got {type(outcome).__name__}: {outcome}"
    assert "origin/main" in str(outcome)


def test_a_shallow_checkout_fetches_main_and_finds_the_branch_point(tmp_path, monkeypatch):
    """CI's checkout could be shallow or lack origin/main: the guard fetches what it needs."""
    origin = tmp_path / "origin"
    origin.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(origin)], check=True)
    for name in ("a.txt", "b.txt", "c.txt"):
        _commit(origin, name)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", "--depth", "1", origin.as_uri(), str(work)], check=True)
    subprocess.run(["git", "update-ref", "-d", "refs/remotes/origin/main"], cwd=work, check=True)
    _commit(work, "branch.txt")
    outcome = _outcome_in(repo=work, monkeypatch=monkeypatch)
    main_tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=origin, capture_output=True,
                              text=True, check=True).stdout.strip()
    assert outcome == main_tip, f"got {type(outcome).__name__}: {outcome}"


def test_components_css_is_byte_for_byte_what_main_has():
    on_main = _git("show", f"{_where_this_branch_left_main()}:{COMPONENTS_CSS}")
    assert on_main.returncode == 0
    assert (ROOT / COMPONENTS_CSS).read_bytes() == on_main.stdout


def test_the_layout_loads_no_new_script():
    scripts = [s.split("?")[0] for s in re.findall(r'<script src="([^"]+)"', render(PLAIN))]
    assert scripts == ["/static/js/motion.js", "/static/js/htmx.min.js"]


# ---------- Gate 4: the guard on the end of app.css ----------


def lines_added_at_the_end(before: str, after: str) -> list[str]:
    """The non-blank lines `after` adds past the last line of `before`; trailing blanks ignored."""
    old = before.replace("\r\n", "\n").rstrip("\n").split("\n")
    new = after.replace("\r\n", "\n").rstrip("\n").split("\n")
    added: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag in ("insert", "replace") and i2 == len(old) and j2 - j1 > i2 - i1:
            added += new[j1:j2]
    return [line for line in added if line.strip()]


OLD = "/* top */\n.a { color: red; }\n.b { color: blue; }\n.z { color: green; }\n"


def test_a_block_added_at_the_end_is_caught():
    assert lines_added_at_the_end(OLD, OLD + "/* new page */\n.c { margin: 0; }\n") == [
        "/* new page */", ".c { margin: 0; }"]


def test_a_block_added_after_a_changed_last_line_is_caught():
    after = OLD.replace(".z { color: green; }", ".z { color: teal; }\n.c { margin: 0; }")
    assert lines_added_at_the_end(OLD, after)


@pytest.mark.parametrize("after", [
    OLD.replace(".b {", ".c { margin: 0; }\n.b {"),              # a line added in the middle
    OLD.replace(".z { color: green; }\n", ""),                    # the last rule removed
    OLD.replace(".z { color: green; }", ".z { color: teal; }"),  # the last line edited in place
    OLD + "\n\n",                                                  # only blank lines at the end
    OLD.replace("\n", "\r\n"),                                     # line endings only
])
def test_a_change_that_adds_nothing_at_the_end_passes(after):
    assert lines_added_at_the_end(OLD, after) == []


def test_this_branch_adds_no_line_at_the_end_of_app_css():
    on_main = _git("show", f"{_where_this_branch_left_main()}:{APP_CSS}")
    assert on_main.returncode == 0
    now = (ROOT / APP_CSS).read_text(encoding="utf-8")
    added = lines_added_at_the_end(on_main.stdout.decode("utf-8"), now)
    assert not added, (
        "This branch adds lines at the end of app.css, where every styling PR used to add its block "
        "and so conflicted with the next one. A page's or feature's styles go in their own file "
        "under static/css/pages/ (the top of app.css says how); a rule every page shares goes next "
        "to the rules it belongs with. Added at the end:\n" + "\n".join(added))
