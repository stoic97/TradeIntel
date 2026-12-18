"""TICKET-1259: every sample page carries one button, "Use my tradebook", to the login screen.

The gate, line by line:
1. "See a demo" on the door opens the sample's home with no account, and nothing is
   asked of the visitor on the way: one tap, no redirect, no form.
2. Every /sample page keeps the line that says the trader is invented, and carries exactly
   one button, "Use my tradebook", that opens the login screen (/signup until the login
   screen of its own lands) in one tap. The old link, "Run this on my trades", is gone.
3. The sample still needs no account and stores nothing for a visitor. No row: that is
   914's test, test_sample.py::test_the_record_is_read_once_and_a_visit_stores_nothing,
   kept, not repeated. No cookie: checked here, on every page this file walks.

"Every sample page" is every page reachable from /sample by its own links, walked signed
out, not a list typed here, so a page added later is covered without editing this file.

The words are the ticket's, typed here from its text (rule 16): the button "Use my
tradebook" (D9 pending), the invented-trader line "Sample trader, invented. These aren't
your trades." (914's, unchanged).
"""

from __future__ import annotations

import re
from html import unescape

from fastapi.testclient import TestClient

from tests.helpers.read_again import words
from tests.helpers.worlds import signed_out

LINE = "Sample trader, invented. These aren't your trades."
BUTTON = "Use my tradebook"
LOGIN_SCREEN = "/signup"
OLD_LINK = "Run this on my trades"

ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.DOTALL)
HREF = re.compile(r'\bhref="([^"]*)"')
CLASS = re.compile(r'\bclass="([^"]*)"')


def anchors(page: str) -> list[tuple[str, str, str]]:
    """(href, class, words) of every <a> on the page; an <a> with no href reads as ""."""
    found = []
    for attrs, inner in ANCHOR.findall(page):
        href = HREF.search(attrs)
        cls = CLASS.search(attrs)
        found.append(
            (
                unescape(href.group(1)) if href else "",
                cls.group(1) if cls else "",
                " ".join(unescape(re.sub(r"<[^>]+>", " ", inner)).split()),
            )
        )
    return found


def main_of(page: str) -> str:
    return page[page.index("<main") : page.index("</main>")]


def sample_pages(v: TestClient) -> dict[str, object]:
    """Every /sample page reachable from /sample by its links, signed out: path -> response."""
    seen: dict[str, object] = {}
    todo = ["/sample"]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        response = v.get(path, follow_redirects=False)
        seen[path] = response
        if response.status_code != 200:
            continue
        for href, _, _ in anchors(response.text):
            href = href.split("#")[0].split("?")[0]
            if href.startswith("/sample") and href not in seen:
                todo.append(href)
    return seen


def test_every_sample_page_has_the_line_and_one_button_to_the_login_screen(engine):
    pages = sample_pages(signed_out())
    assert len(pages) > 10, sorted(pages)  # home, chapters, facts, their lists, days
    for path, response in pages.items():
        assert response.status_code == 200, path
        page = response.text
        assert LINE in words(main_of(page)), path
        buttons = [a for a in anchors(page) if a[2] == BUTTON]
        assert len(buttons) == 1, (path, buttons)
        href, cls, _ = buttons[0]
        assert href == LOGIN_SCREEN, (path, href)
        assert "btn" in cls.split(), (path, cls)  # a button, not a text link
        assert OLD_LINK not in words(page), path


def test_no_sample_page_sets_a_cookie_for_a_visitor(engine):
    for path, response in sample_pages(signed_out()).items():
        assert "set-cookie" not in response.headers, (path, response.headers.get("set-cookie"))


def test_the_button_opens_the_login_screen_in_one_tap(engine):
    v = signed_out()
    href = [a[0] for a in anchors(v.get("/sample").text) if a[2] == BUTTON]
    assert href == [LOGIN_SCREEN], href
    response = v.get(href[0], follow_redirects=False)
    assert response.status_code == 200
    assert 'name="password"' in response.text  # the login screen's form, not the door again


def test_the_doors_way_to_the_sample_opens_its_home_with_no_account(engine):
    v = signed_out()
    to_sample = [a for a in anchors(v.get("/").text) if a[0] == "/sample"]
    assert len(to_sample) == 1, to_sample
    assert to_sample[0][2] == "See a demo", to_sample  # 1254's button, the gate's words
    response = v.get(to_sample[0][0], follow_redirects=False)
    assert response.status_code == 200  # no sign-in, no redirect on the way
    page = response.text
    assert LINE in words(main_of(page))
    assert "<form" not in main_of(page).lower()  # nothing is asked of him
    assert "<input" not in main_of(page).lower()
    assert "set-cookie" not in response.headers
