"""TICKET-1413: calculated charges are there by default, labelled, with the before-charges figure
one tap away and the brokerage a tap to change. The one tap is the card's "How it's worked ›"
opener now (29 Dec 2026): the charges lines and "See before charges" moved into it.

Synthetic Dhan rows only, through the real upload. The after-charges figure is worked by hand
from rates.yaml and brokerage.yaml, before the pages were built; nothing here is program output.

One made-up file, two trades on 1 Oct 2024, 100 units each. MCX options, so every rate is on the
premium: exchange 0.000418 both sides, SEBI 0.000001 both sides, stamp 0.00003 on the buy, CTT
0.0005 on the sell, GST 0.18 on exchange + SEBI + brokerage. Dhan's plan: Rs 20 per executed order,
so Rs 20 and GST 3.60 = 23.60 on each side.

Trade A, bought at 50.00 and sold at 43.00, before charges -700:
    buy 5,000:  2.09 + 0.005 + 0.15 + 0.18 x 2.095 (0.3771)        = 2.6221   + 23.60 = 26.2221
    sell 4,300: 1.7974 + 0.0043 + 2.15 + 0.18 x 1.8017 (0.324306)  = 4.276006 + 23.60 = 27.876006
    charges 54.098106
Trade B, bought at 60.00 and sold at 63.00, before charges +300:
    buy 6,000:  2.508 + 0.006 + 0.18 + 0.18 x 2.514 (0.45252)      = 3.14652  + 23.60 = 26.74652
    sell 6,300: 2.6334 + 0.0063 + 3.15 + 0.18 x 2.6397 (0.475146)  = 6.264846 + 23.60 = 29.864846
    charges 56.611366

Before charges -400. Charges 110.709472. After charges -510.709472.
At Rs 10 per order the brokerage and its GST fall by 4 x 10 x 1.18 = 47.20: charges 63.509472,
after charges -463.509472. Pages round to whole rupees once, half away from zero: 111 (.71 up)
and -511 (.71, away from zero); 64 (.51 up) and -464 (.51, away from zero).
"""

from __future__ import annotations

import html
import re
from dataclasses import replace
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import select

from scripts import make_dhan_global_fixture as stated_file
from services.production.api import charges_words, routes_upload
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.dhan_joined_files import GLOBAL_TEXT, TRADE_TEXT
from tests.helpers.form_token import token_for
from tests.helpers.openers import split
from tests.helpers.read_again import read_again, send, upload_older
from tests.helpers.upload import the_import, upload, upload_client, upload_engine

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
CONTRACT = "WIDGETOIL 17 OCT 6950 CALL"


def _row(day: str, at: str, side: str, price: int) -> str:
    return (
        f"{day},{at},{CONTRACT},{side},INTRADAY,MCX,Commodity,100,{price}.00,{price * 100}.00,"
        "Traded"
    )


def _file(day: str) -> bytes:
    rows = (
        _row(day, "10:00:00", "BUY", 50),
        _row(day, "10:30:00", "SELL", 43),
        _row(day, "11:00:00", "BUY", 60),
        _row(day, "11:30:00", "SELL", 63),
    )
    return ("\n".join((HEADER, *rows)) + "\n").encode()


FILE = _file("2024-10-01")
CHARGES, AFTER = D("110.709472"), D("-510.709472")
LABEL = "Charges (calculated, not from your broker): ₹111."

# New words, for D9 on the ticket; typed here, never read back from charges_words.
OPENER = "How it's worked"
BEFORE = "Before charges: −₹400."
CHANGE = "Change your brokerage"
NOT_CALCULATED = "Scope has not calculated charges for these trades."
TOLD = (
    "Your figures have changed. They now take off charges Scope calculated from the published "
    "rates and your brokerage, not charges from your broker. Your result before charges is one "
    "tap away, under Net P&L."
)
OLD_PROMISE = "We do not estimate what is not in"


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def said(page: str) -> str:
    """The page's words, with an inline figure or link closed up against its sentence."""
    page = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", page, flags=re.DOTALL)
    page = re.sub(r"</?(span|a)\b[^>]*>", "", page)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def get(client, path: str) -> str:
    page = client.get(path)
    assert page.status_code == 200, (path, page.status_code)
    return page.text


def net_shown(home: str) -> str:
    kpi = re.search(r'hs-kpi--net".*?hs-kpi__fig[^>]*>([^<]+)<', home, re.DOTALL)
    assert kpi
    return html.unescape(kpi.group(1)).strip()


def before_tap(page: str) -> str:
    """What one tap opens: the money card's "How it's worked ›" opener, a details element closed
    until it is tapped, that holds the result before charges."""
    found = [o for o in split(page)[0] if "Before charges:" in said(o)]
    assert len(found) == 1, "no before-charges opener"
    assert " open" not in found[0].split(">", 1)[0]
    return said(found[0])


def send_file(client, content: bytes = FILE) -> None:
    assert upload(client, content=content, name="made-up.csv").status_code in (302, 303)


# ---- gates 1 and 2: there without a step, at the hand-worked figure, under the signed label


def test_the_stored_result_is_the_hand_worked_one(client, engine):
    send_file(client)
    with make_session(engine) as sess:
        trips = sess.scalars(select(m.Trip)).all()
        assert sum((t.fees for t in trips), D(0)) == CHARGES
        assert sum((t.net for t in trips), D(0)) == AFTER


def test_home_shows_the_after_charges_figure_with_the_signed_label(client):
    send_file(client)
    home = get(client, "/")
    assert net_shown(home) == "−₹511"
    assert LABEL in said(home)


@pytest.mark.parametrize("path", ["/", "/mirror"])
def test_the_before_charges_figure_is_one_tap_from_the_headline(client, path):
    send_file(client)
    page = get(client, path)
    assert LABEL in said(page)
    tap = before_tap(page)
    assert tap.startswith(OPENER)
    assert BEFORE in tap


@pytest.mark.parametrize("path", ["/", "/mirror"])
def test_the_before_charges_figure_is_the_files_own_to_the_rupee(client, path):
    """Trade B alone: 300 in the file, 243.388634 after charges of 56.611366. The charges are
    printed as the charges page prints them, before less after, each rounded once, half away from
    zero: 300 - 243 (.39 down) = 57, so the printed parts, 243 and 57, add up to the file's 300."""
    rows = (_row("2024-10-01", "11:00:00", "BUY", 60), _row("2024-10-01", "11:30:00", "SELL", 63))
    send_file(client, ("\n".join((HEADER, *rows)) + "\n").encode())
    page = get(client, path)
    assert "Charges (calculated, not from your broker): ₹57." in said(page)
    assert "Before charges: +₹300." in before_tap(page)


@pytest.mark.parametrize("production", [False, True])
def test_the_import_check_says_the_charges_and_opens_the_brokerage(client, engine, production):
    send_file(client)
    settings = client.app.state.settings
    client.app.state.settings = replace(settings, production=production)
    page = get(client, f"/imports/{the_import(engine)}")
    client.app.state.settings = settings
    # The signed words of "What we read", and no figure: the guess is asked before any is shown.
    assert "Charges in the file no — calculated, not from your broker" in said(page)
    assert "₹" not in page
    assert f'href="/imports/{the_import(engine)}/charges"' in page
    assert CHANGE in said(page)
    assert OLD_PROMISE not in said(page)


# ---- gate 1: the tap to change the brokerage


def test_the_charges_step_offers_the_four_figures_each_one_tap(client, engine):
    send_file(client)
    page = get(client, f"/imports/{the_import(engine)}/charges")
    taps = re.findall(
        r'<button[^>]*type="submit"[^>]*name="per_order"[^>]*value="(\d+)"[^>]*>([^<]+)<', page
    )
    assert taps == [("0", "₹0"), ("10", "₹10"), ("15", "₹15"), ("20", "₹20")]


def test_the_charges_step_says_before_the_charges_and_after(client, engine):
    send_file(client)
    page = said(get(client, f"/imports/{the_import(engine)}/charges"))
    assert "Before charges −₹400" in page
    assert "Charges (calculated, not from your broker) ₹111" in page
    assert "After charges −₹511" in page


def test_the_step_asks_him_to_choose_what_he_pays(client, engine):
    send_file(client)
    page = said(get(client, f"/imports/{the_import(engine)}/charges"))
    assert "Choose what you pay per executed order" in page
    assert charges_words.PICK == "Choose what you pay per executed order"


def test_a_tap_on_ten_rupees_moves_the_headline_to_the_hand_worked_figure(client, engine):
    send_file(client)
    answer = client.post(
        f"/imports/{the_import(engine)}/brokerage",
        data={"csrf_token": token_for(client), "broker": "dhan", "per_order": "10"},
        follow_redirects=False,
    )
    assert answer.status_code == 303
    home = get(client, "/")
    assert net_shown(home) == "−₹464"
    assert "Charges (calculated, not from your broker): ₹64." in said(home)
    assert BEFORE in before_tap(home)
    page = get(client, f"/imports/{the_import(engine)}/charges")
    pressed = re.findall(r'<button[^>]*aria-pressed="true"[^>]*value="(\d+)"', page)
    assert pressed == ["10"]


# ---- gate 1: charges the broker states are unchanged


def test_a_file_that_states_its_charges_is_never_called_calculated(client, engine):
    assert (
        upload(client, content=stated_file.build(), name="global-transactions.csv").status_code
        == 303
    )
    with make_session(engine) as sess:
        assert set(sess.scalars(select(m.TripCharge.source))) == {"statement"}
    for path in ("/", "/mirror", f"/imports/{the_import(engine)}"):
        page = get(client, path)
        assert "calculated, not from your broker" not in said(page), path
        assert "Before charges:" not in said(page), path


def connect_dhan(client) -> None:
    """Dhan connected through the fake: the four fills of dhan_fake.CLEAN_AS_API."""
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": "1000000001",
            "token": made_up_token("1000000001"),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    get(client, answer.headers["location"])


def assert_nothing_new_is_said(client, engine) -> None:
    """None of this ticket's lines on any page that can carry one."""
    step = f"/imports/{the_import(engine)}/charges"
    for path in ("/", "/mirror", f"/imports/{the_import(engine)}", step):
        page = get(client, path)
        assert "Before charges:" not in said(page), path
        assert "Before charges:" not in said(page), path
        assert CHANGE not in said(page), path
        assert TOLD not in said(page), path
        if path != "/mirror":  # main says its own calculated total there
            assert "calculated, not from your broker" not in said(page), path


def test_a_connected_brokers_figures_are_exactly_as_on_main(client, engine):
    """The review itself, figure for figure, is test_single_broker_review_on_main's. Here: what
    main says beside the result stays, and nothing this ticket adds joins it on any page."""
    connect_dhan(client)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Import)).one().export_date_source == "connection"
    assert_nothing_new_is_said(client, engine)
    review = said(get(client, "/mirror"))
    assert "Charges (calculated, not from your broker): ₹118." in review
    assert net_shown(get(client, "/")) == "−₹73"


def test_a_connected_broker_is_not_told_his_figures_changed(client, engine, monkeypatch):
    """His earlier reading had no charges looked for: the line would point at a tap he hasn't."""
    _read_before_charges(client, monkeypatch)
    connect_dhan(client)
    assert TOLD not in said(get(client, "/"))
    assert _told_at(engine) is None


def test_calculated_charges_never_speak_for_charges_his_file_states(client, engine):
    """Dhan's two files read as one record: Global Transactions states its charges, the trade
    file has no charges column. The record's total holds his broker's own figures too, so no new
    line calls it calculated."""
    answer = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[
            ("file", ("TRADE_HISTORY_CSV_made_up.csv", TRADE_TEXT.encode(), "text/csv")),
            ("file", ("global.csv", GLOBAL_TEXT.encode(), "text/csv")),
        ],
        follow_redirects=False,
    )
    assert answer.status_code == 303
    with make_session(engine) as sess:
        assert set(sess.scalars(select(m.TripCharge.source))) == {"statement", "calculated"}
    assert_nothing_new_is_said(client, engine)


# ---- gate 4: what replaces "We do not estimate what is not in the file"


def test_a_file_scope_cannot_price_says_so_and_promises_nothing_it_does_not_keep(client, engine):
    send(client)  # early January 2024: before the rate table starts
    for path in ("/mirror", f"/imports/{the_import(engine)}", "/mirror/fact/charges"):
        page = said(get(client, path))
        assert OLD_PROMISE not in page, path
    assert NOT_CALCULATED in said(get(client, "/mirror"))
    assert NOT_CALCULATED in said(get(client, f"/imports/{the_import(engine)}"))


# ---- gate 5: told once


def _read_before_charges(client, monkeypatch) -> None:
    """His file, read by the code from before charges were worked out at upload."""
    with monkeypatch.context() as older:
        older.setattr(routes_upload, "_charges_for", lambda *a, **k: None)
        assert upload_older(client, older, content=FILE, logic=False).status_code in (302, 303)


def _told_at(engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        return getattr(trader, "charges_told_at", "no such column")


def test_a_trader_whose_figures_change_is_told_once(client, engine, monkeypatch):
    _read_before_charges(client, monkeypatch)
    home = get(client, "/")
    assert net_shown(home) == "−₹400"
    assert TOLD not in said(home)  # nothing has changed yet
    assert read_again(client, the_import(engine)).status_code == 303
    changed = get(client, "/")
    assert net_shown(changed) == "−₹511"
    assert TOLD in said(changed)
    assert isinstance(_told_at(engine), datetime)
    assert TOLD not in said(get(client, "/"))


def test_he_is_not_told_again_when_he_changes_his_brokerage(client, engine, monkeypatch):
    _read_before_charges(client, monkeypatch)
    read_again(client, the_import(engine))
    get(client, "/")
    client.post(
        f"/imports/{the_import(engine)}/brokerage",
        data={"csrf_token": token_for(client), "broker": "dhan", "per_order": "10"},
    )
    assert TOLD not in said(get(client, "/"))


def test_a_trader_whose_figures_were_always_after_charges_is_never_told(client, engine):
    send_file(client)
    assert TOLD not in said(get(client, "/"))
    assert _told_at(engine) is None


def test_the_flag_is_a_new_empty_column_on_the_migration_after_mains_head():
    migration = Path("migrations/versions/0053_charges_told.py")
    assert migration.is_file()
    text = migration.read_text(encoding="utf-8")
    assert 'down_revision = "0052"' in text
    assert re.search(r'"charges_told_at".*nullable=True', text)


# ---- gate 3: under the headline on a phone too


def test_on_a_phone_the_charges_lines_sit_in_the_opener_under_the_date_range():
    """Home's card sets an order for its parts on a phone; a part with none jumps to the top. The
    charges lines moved into the card's opener (29 Dec 2026), which sits on the date-range line,
    above the KPIs, so the candles keep the attention."""
    pages = Path("services/production/api/static/css/pages")
    home = (pages / "home.css").read_text(encoding="utf-8")
    ours = (pages / "figure-opener.css").read_text(encoding="utf-8")

    def order(css: str, part: str) -> int:
        found = re.search(rf"\.{part} \{{ order: (\d+);", css)
        assert found, part
        return int(found.group(1))

    assert order(home, "hs-ap__title") <= order(ours, "hs-ap > \\.fx--hs") < order(home, "hs-kpis")
    card = Path("services/production/api/templates/home/_account_progress.html").read_text(
        encoding="utf-8"
    )
    assert card.index("home/_charges.html") < card.index('class="hs-kpis"')


def test_home_folds_the_charges_into_one_line_that_opens_to_them(client):
    """rikk's seventh review of Scope home (26 Dec 2026): the charges and their caveats were five
    lines above the result; one line now, opening to the signed lines. Moved by hand (Scope's
    first page as one story, the same day): the line is the Charges row of Where the money went,
    "Charges, calculated −₹111" (LABEL's figure, worked by hand above), under the result, and
    "How the charges were counted" opens to the signed lines. Moved again (29 Dec 2026): those
    lines are in the card's one "How it's worked ›" opener, on its heading's line."""
    send_file(client)
    home = client.get("/mirror").text
    row = re.search(r'<div class="home-money__row" data-money="charges">(.*?)</div>', home, re.S)
    assert row, "Where the money went has no Charges row"
    assert said(row.group(1)) == "Charges, calculated −₹111"
    fold = before_tap(home)
    assert LABEL in fold
    at = home.index('<details class="fx')
    assert home.index("Counted from your file") < home.index('id="money"') < at


def test_the_charges_pill_keeps_its_words_together(client):
    """The pill was a flex box with a gap; with its words and figure as separate items the gap fell
    before the comma ("₹110 , calculated"). Changed by hand (one story): the row's name keeps its
    words in one span, the figure in its own cell."""
    send_file(client)
    home = client.get("/mirror").text
    name = re.search(r'data-money="charges">\s*<span class="home-money__name">(.*?)</span>', home)
    assert name and name.group(1) == "Charges, calculated"
