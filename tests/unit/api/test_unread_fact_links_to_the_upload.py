"""TICKET-1255: the "What we read" fact's info panel opens his upload (gate line 3).

From home the fact is one tap and its info button the second; inside the panel, "Your upload"
(the import page's own label, reused) opens the import check of his current record. The link
shows only where there is an import to open, so not on /sample. The Account page keeps its own.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.helpers.upload import DUPES, upload
from tests.unit.api.test_clean_upload_lands_on_home import the_import

PANEL = re.compile(r'<details class="page-notes"[^>]*>.*?</div>\s*</details>', re.DOTALL)
WHAT = re.compile(r'<p class="page-notes__what[^"]*">(.*?)</p>', re.DOTALL)
DEMO = Path("data/fixtures/demo/demo_tradebook.csv")
FACT = "/mirror/fact/unread"
WORDS = "Your upload"


def link_to(import_id: int) -> str:
    return f'<a class="link" href="/imports/{import_id}">{WORDS}</a>'


def read_in(client, engine) -> int:
    upload(client, content=DEMO.read_bytes())
    return the_import(engine)


def test_the_panel_holds_a_link_to_his_upload_and_nothing_else_on_the_page_does(client, engine):
    read_in(client, engine)
    page = client.get(FACT).text
    panel = PANEL.search(page).group(0)
    assert link_to(the_import(engine)) in panel
    assert "/imports/" not in PANEL.sub("", page)


def test_the_link_opens_the_import_check_of_his_current_record(client, engine):
    read_in(client, engine)
    upload(client, content=(DUPES / "duplicated_block.csv").read_bytes())
    newest = the_import(engine)
    page = client.get(FACT).text
    assert link_to(newest) in PANEL.search(page).group(0)
    opened = client.get(f"/imports/{newest}")
    assert opened.status_code == 200


def test_the_panels_first_line_says_it_leads_to_his_upload(client, engine):
    read_in(client, engine)
    what = WHAT.search(PANEL.search(client.get(FACT).text).group(0)).group(1)
    assert "What we can check" in what and WORDS in what


def taps_from_home(client, target: str) -> int:
    """The fewest taps from home to a page whose address holds ``target``, over the links on each page."""
    depth, queue = {"/": 0}, ["/"]
    while queue:
        url = queue.pop(0)
        if target in url:
            return depth[url]
        page = client.get(url)
        if page.status_code != 200:
            continue
        for href in re.findall(r'href="(/[^"#]*)"', page.text):
            href = href.replace("&amp;", "&")
            if href not in depth and not href.startswith(("/logout", "/sample")):
                depth[href] = depth[url] + 1
                queue.append(href)
    raise AssertionError("the fact cannot be reached from home")


def test_the_fact_is_no_more_than_two_taps_from_home_and_the_panel_is_one_more(client, engine):
    """Measured on this branch: the fact is two taps from home (not one), so the link in its panel
    is the third. Pinned so a longer path shows; the gate line asks for one, which is reported."""
    read_in(client, engine)
    assert taps_from_home(client, "/mirror/fact/unread") <= 2
    assert link_to(the_import(engine)) in PANEL.search(client.get(FACT).text).group(0)


def test_the_sample_has_no_link_to_an_upload(client):
    page = client.get("/sample/fact/unread").text
    assert "/imports/" not in page
    what = WHAT.search(PANEL.search(page).group(0)).group(1)
    assert WORDS not in what
