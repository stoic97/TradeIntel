"""The upload page says which broker works and how to get the file [TICKET-829].

A trader cannot find "the trade-level export" from that phrase. The steps name the
export the way the broker does, the same names a rejection gives him (the broker's file map),
and show the shape of the file name so he can tell he has the right one.

TICKET-1274: Dhan Web no longer has the "All Exchange Transactions" menu, and no current
trade-level download is known. Dhan's three steps go; the page says the two sentences rikk
signed on the ticket (ruling and D9, comment 18584, 18 Dec 2026), typed here from that comment.
"""

from __future__ import annotations

import html
import re

from services.production.ctr.intake import outcomes
from tests.unit.api.templating import template_env


def page() -> str:
    return (
        template_env()
        .get_template("upload.html")
        .render(
            title="Upload your tradebook",
            csrf_token="x",
            error=None,
            today="2026-09-08",
        )
    )


def idle_part() -> str:
    return page().split('class="upload__idle"', 1)[1].split('class="upload__reading"', 1)[0]


def steps() -> list[str]:
    listed = re.search(r'<ol class="upload__steps[^"]*">(.*?)</ol>', idle_part(), re.DOTALL)
    assert listed, "the page has no list of steps"
    items = re.findall(r"<li>(.*?)</li>", listed[1], re.DOTALL)
    return [html.unescape(" ".join(re.sub(r"<[^>]+>", " ", i).split())) for i in items]


def test_it_says_which_brokers_work():
    assert "Works with: Dhan, Groww, Zerodha and Fyers (more coming)" in idle_part()


DHAN_SIGNED = (
    "Dhan Web has no download of your trades today. "
    "If you already have a file named TRADE_HISTORY_CSV_<client>_<from>_<to>, upload it here."
)
"""The two sentences signed on TICKET-1274 (comment 18584), typed from the comment."""


def dhan_html() -> str:
    found = re.search(r'<p class="body-small upload__dhan">(.*?)</p>', idle_part(), re.DOTALL)
    assert found, "the page has no Dhan paragraph"
    return found[1]


def dhan_said() -> str:
    return html.unescape(" ".join(re.sub(r"<[^>]+>", " ", dhan_html()).split())).replace(" ,", ",")


def test_dhan_says_the_signed_words_exactly():
    """1274: a test pins the Dhan words to the ones signed on the ticket."""
    assert dhan_said() == DHAN_SIGNED


def test_the_dhan_file_name_is_shown_as_a_file_name():
    """The name is styled as it was in the old last step, so he can match it by eye."""
    assert (
        '<span class="upload__file-name">TRADE_HISTORY_CSV_&lt;client&gt;_&lt;from&gt;_&lt;to&gt;'
        "</span>" in dhan_html()
    )


def test_no_line_sends_him_to_a_dhan_menu_that_is_gone():
    """1274: Dhan Web's profile has neither "All Statements" nor "All Exchange Transactions"
    (checked on Dhan Web, 18 Dec 2026), so the page must not tell him to open them. The file
    map still names that export for a rejection; that reading is left as verified."""
    assert "All Exchange Transactions" not in idle_part()
    assert "All Statements" not in idle_part()
    assert "To download it from Dhan" not in idle_part()


def test_dhan_has_its_own_heading_and_no_numbered_steps():
    """There is nothing to click through, so Dhan gets a heading and the two sentences."""
    part = idle_part()
    assert '<p class="subhead upload__steps-title">From Dhan</p>' in part
    assert not re.search(r'<ol class="upload__steps upload__steps--dhan', part)


def test_the_upload_tab_says_the_same_about_dhan():
    """Two copies drift: the tab's Dhan note (the broker registry) leads with the same two
    signed sentences, and still says the Dhan app's export is being checked."""
    from services.production.api import brokers

    dhan = next(b for b in brokers.BROKERS if b.key == "dhan")
    assert dhan.note == DHAN_SIGNED + " We are checking the Dhan app's export."


def test_the_steps_come_before_the_form():
    assert idle_part().index("upload__dhan") < idle_part().index("<form")
    assert idle_part().index("upload__steps") < idle_part().index("<form")


def test_the_existing_description_of_the_file_stays():
    assert "The trade-level export from your broker" in idle_part()
    assert "Not the profit-and-loss statement." in idle_part()


def test_the_reading_state_does_not_repeat_the_steps():
    assert "upload__steps" not in page().split('class="upload__reading"', 1)[1]


def groww_steps() -> list[str]:
    listed = re.search(
        r'<ol class="upload__steps upload__steps--groww[^"]*">(.*?)</ol>', idle_part(), re.DOTALL
    )
    assert listed, "the page has no Groww steps"
    items = re.findall(r"<li>(.*?)</li>", listed[1], re.DOTALL)
    return [html.unescape(" ".join(re.sub(r"<[^>]+>", " ", i).split())) for i in items]


def test_groww_has_its_own_three_steps_in_its_maps_words():
    """TICKET-895: the export's name and place are Groww's map's, as Dhan's are Dhan's."""
    groww = next(a for a in outcomes.ADAPTERS if a.adapter_id == "groww_orders_v1")
    wanted = groww.file_map().wanted
    assert len(groww_steps()) == 3
    assert wanted.broker_name in groww_steps()[0]
    assert "Order History <from> to <to>.xlsx" in groww_steps()[2]


def test_the_file_picker_takes_an_excel_file():
    assert 'accept=".csv,.txt,.xlsx"' in idle_part()
