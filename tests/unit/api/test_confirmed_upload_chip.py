"""TICKET-1356: a file read from the columns he confirmed gets the broker chip too.

Found in the production UAT of the chip's ticket (21 Dec): a Dhan file got the chip and the Manage
menu, an "Other broker" file got no chip at all, because the chip knew only the checked readers.

Gate 1: a confirmed-columns record shows the chip "From your file of {day}", under the broker name
he chose, or "Other broker" if he typed a name not on the list, with the same Manage menu a file
record has. Gate 2: one upload with no named broker, one with a named broker.

The words are typed below from the chip's signed D9 (comment 18511 on the chip's ticket, signed in
18512) and from step 1's card name "Other broker", not read back from the code. Every file here is
made up.
"""

from __future__ import annotations

import html as html_lib
import re
import textwrap
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.helpers import worlds
from tests.helpers.form_token import token_for

IST = ZoneInfo("Asia/Kolkata")

# --- the words, typed from comment 18511 and step 1's card ------------------------------------
LABEL = "Your broker"
MANAGE = "Manage"
YOUR_ACCOUNTS = "Your accounts"
CONNECT_ANOTHER = "Connect another broker"
UPLOAD_A_FILE = "Upload a file"
FETCH_NOW = "Fetch now"
OTHER_BROKER = "Other broker"
KOTAK = "Kotak Securities"

# One made-up layout: a title line, then the header; the date column carries the time.
HEADER = ("Contract", "B/S", "Traded Qty", "Trade Price", "Trade Date Time", "Remarks")
FILE = textwrap.dedent(
    """\
    Made-up trade report,,,,,
    Contract,B/S,Traded Qty,Trade Price,Trade Date Time,Remarks
    RELIANCE,B,10,1300.00,17-11-2026 09:20:05,made up
    RELIANCE,S,10,1310.50,17-11-2026 10:05:40,made up
    """
).encode()
PICKS = {
    "symbol": "Contract",
    "side": "B/S",
    "quantity": "Traded Qty",
    "price": "Trade Price",
    "date": "Trade Date Time",
    "time": "in_date",
    "exchange": "none",
    "unit": "units",
}


def _text(html: str) -> str:
    """What the chip says in words: the logo or its mark is drawn, not read."""
    html = re.sub(r'<span class="broker-logo[^"]*"[^>]*aria-hidden="true">[^<]*</span>', " ", html)
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _chip(html: str) -> str:
    found = re.search(r'<section class="account-chip".*?</section>', html, flags=re.S)
    return found.group(0) if found else ""


def _menu(chip: str) -> str:
    found = re.search(r'<details class="account-chip__manage">.*?</details>', chip, flags=re.S)
    return found.group(0) if found else ""


def _from_today() -> str:
    """Typed from the signed form 'From your file of {day}': the day as every page writes it."""
    today = datetime.now(IST)
    return f"From your file of {today:%d} {today:%b} {today:%Y}"


@pytest.fixture()
def fresh(engine):
    """rikk, signed up and consented with nothing uploaded; "other" is signed up beside him."""
    return worlds.client_of(worlds.TWO_TRADERS, engine)


def _read_by_columns(client, broker: str, name: str | None = None) -> None:
    """Drop the file under a broker with no checked reader, confirm every column, read it."""
    data = {"csrf_token": token_for(client), "broker": broker}
    if name:
        data["name"] = name
    dropped = client.post(
        "/upload",
        data=data,
        files=[("file", ("trades.csv", FILE, "text/csv"))],
        follow_redirects=False,
    )
    assert dropped.status_code == 303, _text(dropped.text)
    found = re.fullmatch(r"/upload/columns/(\d+)", dropped.headers["location"])
    assert found, dropped.headers["location"]
    map_id = int(found.group(1))
    answers = ("in_date", "none", "lots", "units")
    for field, column in PICKS.items():
        at = column if column in answers else HEADER.index(column)
        tapped = client.post(
            f"/upload/columns/{map_id}",
            data={"csrf_token": token_for(client), "field": field, "column": str(at)},
            follow_redirects=False,
        )
        assert tapped.status_code == 303
    read = client.post(
        f"/upload/columns/{map_id}/read",
        data={"csrf_token": token_for(client)},
        follow_redirects=False,
    )
    assert read.status_code in (200, 303)


# ---------- gate 1 and 2: a name not on the list shows as "Other broker" ----------


def test_a_typed_broker_not_on_the_list_shows_other_broker_from_your_file(fresh):
    _read_by_columns(fresh, "other", name="Hill Securities")
    # TICKET-1362: on Home the broker is one line in the top row, with the same name and mark.
    line = re.search(r'<p class="hs-chipline">.*?</p>', fresh.get("/").text, flags=re.S)
    assert line, "no broker line on /"
    said = _text(line.group(0))
    assert said.startswith(f"{OTHER_BROKER} · {_from_today()}"), said
    assert "Hill Securities" not in said
    assert re.search(r'broker-logo--mark"[^>]*aria-hidden="true">\+</span>', line.group(0))
    # The Account page draws no chip: the broker shows once there, in Your brokers.
    assert '<section class="account-chip"' not in fresh.get("/account").text
    for path in ("/journals/catch-up", "/upload"):
        page = fresh.get(path)
        assert page.status_code == 200, path
        chip = _chip(page.text)
        assert chip, f"no chip on {path}"
        assert page.text.count('<section class="account-chip"') == 1, path
        assert f'aria-label="{LABEL}"' in chip
        text = _text(chip)
        assert text.startswith(f"{OTHER_BROKER} {_from_today()}"), text
        assert "Hill Securities" not in text, "a typed name not on the list is Other broker"
        # The mark of step 1's Other broker card, not a letter of the typed name.
        assert re.search(r'broker-logo--mark"[^>]*aria-hidden="true">\+</span>', chip)


# ---------- gate 1 and 2: a broker he chose from the list keeps its name ----------


def test_a_broker_chosen_from_the_list_shows_its_name_from_your_file(fresh):
    _read_by_columns(fresh, "kotak")
    chip = _chip(fresh.get("/journals/catch-up").text)
    assert chip, "no chip for a Kotak file read from confirmed columns"
    text = _text(chip)
    assert text.startswith(f"{KOTAK} {_from_today()}"), text
    assert OTHER_BROKER not in text


# ---------- gate 1: the same Manage menu a file record has ----------


@pytest.mark.parametrize(
    ("broker", "name", "shown"),
    [("other", "Hill Securities", OTHER_BROKER), ("kotak", None, KOTAK)],
)
def test_the_manage_menu_is_a_file_records_menu(fresh, broker, name, shown):
    _read_by_columns(fresh, broker, name)
    chip = _chip(fresh.get("/journals/catch-up").text)
    menu = _menu(chip)
    assert menu, "no Manage menu"
    text = _text(menu)
    assert text.startswith(MANAGE)
    assert f"{shown} {_from_today()}" in text
    for action in (YOUR_ACCOUNTS, CONNECT_ANOTHER, UPLOAD_A_FILE):
        assert action in text, action
    # A file record has nothing connected: no Disconnect and no Fetch now.
    assert "Disconnect" not in text
    assert FETCH_NOW not in _text(chip)
    for href in re.findall(r'href="([^"]+)"', menu):
        assert fresh.get(html_lib.unescape(href)).status_code == 200, href


# ---------- what must never be in it ----------


def test_the_chip_says_nothing_about_the_trades_and_another_trader_has_none(fresh):
    _read_by_columns(fresh, "other", name="Hill Securities")
    text = _text(_chip(fresh.get("/journals/catch-up").text)).lower()
    for word in ("₹", "profit", "loss", "trades", "reliance"):
        assert word not in text, word
    other = worlds.log_in(fresh.app, "other")
    assert _chip(other.get("/upload").text) == ""
