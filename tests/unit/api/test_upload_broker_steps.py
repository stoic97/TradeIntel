"""The upload page says which broker works and how to get the file [TICKET-829].

A trader cannot find "the trade-level export" from that phrase. The steps name the
export the way the broker does, the same names a rejection gives him (dhan_filemap.yaml),
and show the shape of the file name so he can tell he has the right one.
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


def test_there_are_three_steps():
    assert len(steps()) == 3


def test_the_steps_use_the_names_a_rejection_gives():
    """Two copies drift: the export's name and place are the broker map's."""
    # Changed by hand for TICKET-1457: Dhan Web now opens Journal by Dhan first, so the step
    # that names the file is the second; it still says both in one sentence.
    wanted = outcomes.ADAPTERS[0].file_map().wanted
    naming = [s for s in steps() if wanted.broker_name in s]
    assert naming and wanted.where_it_lives in naming[0]


def test_the_dhan_steps_are_the_words_signed_on_the_ticket():
    """TICKET-1301, typed from comment 18678 (D9-signed by rikk, comment 18679).

    Changed by hand for TICKET-1457: Dhan's screens as walked on 25 Dec 2026 (Statements &
    Reports opens Journal by Dhan), and the file's missing times said; D9 on that ticket."""
    assert steps() == [
        # Changed again for TICKET-1457: Dhan shows a round initial and no "My Profile".
        "On Dhan Web, open your profile (the round initial at the top right, or "
        "web.dhan.co/index/profile). In its left menu, tap Statements & Reports. Journal by Dhan "
        "opens in a new tab.",
        "In its menu, open Statements & Reports, then Equity & F&O, then Global Transactions. "
        "Pick the financial year and the dates, then press CSV above the table.",
        "Upload the CSV. It has no trade times. A file named TRADE_HISTORY_CSV_<client>_<from>_"
        "<to> from before also works, and its times are used.",
    ]


def test_the_last_step_shows_the_file_name_shape():
    assert "TRADE_HISTORY_CSV_<client>_<from>_<to>" in steps()[2]


def test_the_steps_come_before_the_form():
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
    accept = re.search(r'accept="([^"]+)"', idle_part())
    assert accept, "the file picker names nothing it takes"
    assert ".xlsx" in accept[1].split(",")
