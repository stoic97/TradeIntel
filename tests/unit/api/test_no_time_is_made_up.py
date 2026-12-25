"""TICKET-1304, gate line 2: a day-level file's trades never show a time the file didn't give.

Dhan's Global Transactions CSV gives each trade its day and no time, so the reader writes the
day at midnight in India (definitions_v1.md, "A trade with its day and no time"). Midnight is
not a time anyone traded at: printed as it is, it reads 00:00 or 12:00 am in India, or 18:30
or 6:30 pm where a page forgot to turn it into Indian time. This walks every page a trader can
open from such a record and finds none of the four, and finds the one line that says why a
day's path isn't drawn. The words are from comment 18629, D9-signed in comment 18630.
"""

from __future__ import annotations

import re

from scripts import make_dhan_global_fixture as fixture
from services.production.api import scope_map as SM
from tests.helpers.upload import upload

# What a midnight in India reads as, in India's time and in UTC, in both of the app's styles.
MADE_UP = ("00:00", "12:00 am", "18:30", "6:30 pm")
# Comment 18629 (D9-signed in 18630): the day page, where the day's path would be drawn.
NO_PATH = "Your file gives each trade its day and not its time, so the day's path isn't drawn."
DAY_LINK = re.compile(r'href="(/mirror/day/\d{4}-\d{2}-\d{2})"')
JOURNAL_LINK = re.compile(r'href="(/journals/\d+)"')


def _record(client) -> None:
    response = upload(client, content=fixture.build(), name="global-transactions.csv")
    assert response.status_code == 303, response.text[:400]


def _pages(client) -> dict[str, str]:
    """Every page the record opens: home, each fact, each fact's trades, each day, journals."""
    shown: dict[str, str] = {}

    def get(path: str, *, may_be_absent: bool = False) -> str:
        if path not in shown:
            page = client.get(path)
            if may_be_absent and page.status_code == 404:
                return ""  # not every fact has a page of its trades
            assert page.status_code == 200, (path, page.status_code)
            shown[path] = page.text
        return shown[path]

    get("/mirror")
    for key in SM.FACTS:
        get(f"/mirror/fact/{key}")
        get(f"/mirror/fact/{key}/trades", may_be_absent=True)
    days = {d for html in list(shown.values()) for d in DAY_LINK.findall(html)}
    assert days, "the record opens no day page"
    for day in sorted(days):
        get(day)
    journals = get("/journals")
    for journal in sorted(set(JOURNAL_LINK.findall(journals))):
        get(journal)
    return shown


def _main(html: str) -> str:
    """The page's own content, without the site's head and footer."""
    start = html.find("<main")
    end = html.find("</main>")
    return html[start:end] if start != -1 and end != -1 else html


def test_no_page_shows_a_time_the_file_did_not_give(client):
    _record(client)
    for path, html in _pages(client).items():
        body = _main(html)
        for made_up in MADE_UP:
            assert made_up not in body, (path, made_up)


def test_the_day_page_says_why_its_path_is_not_drawn(client):
    """The day's path needs single trades in order. On a Global Transactions record the page's
    one banner says why (the ruling of 19 Dec, test_contract_days.py; its words from 1464), so comment 18629's
    sentence, which says "each trade", stands for a file with times missing on a record of
    trades only."""
    _record(client)
    pages = _pages(client)
    day_pages = [html for path, html in pages.items() if path.startswith("/mirror/day/")]
    assert day_pages
    for html in day_pages:
        body = _main(html)
        assert NO_PATH not in body
        assert "not each trade or its time" in body  # the file's banner (TICKET-1464)
        assert "daychart" not in body


def test_the_worst_days_words_are_the_signed_ones():
    """Comment 18629 (D9-signed in 18630): a worst day from a day-level file."""
    from services.production.api import scope_facts as SF

    assert SF.NO_TIMES_SPAN == "no times in your file"
    assert SF.NO_TIMES_ORDER == "Your file gives no times, so which came first isn't known."
