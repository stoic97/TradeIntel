"""TICKET-1255: after a clean first upload he lands on home; the import check shows only
when it needs something from him.

Clean means: no row set aside as unreadable, no suspected duplicate, and charges priced.
A clean first record goes from "Upload" to home with only the reading in between; any of
the three sends him to the import check first, whose one button goes to home. Neither path
goes through the guess or the reveal.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.api.routes_identity import landing_for
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import DUPES, _two_days, upload

CLEAN = (DUPES / "clean.csv").read_bytes()
ROW = (
    "2026-10-14,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,{price},,Traded"
)
UNREADABLE = CLEAN + (ROW.format(price="") + "\n").encode()
BEFORE_THE_RATE_TABLE = CLEAN.replace(b"2026-10-14", b"2024-01-02")
DUPLICATED = (DUPES / "duplicated_block.csv").read_bytes()

THE_WALK = ("/guess", "/mirror/reveal")


def sent_to(client, content: bytes) -> str:
    return upload(client, content=content).headers["location"]


def walked_through(client, content: bytes) -> list[str]:
    """Every address he is sent to after the upload, until a page is served."""
    hops: list[str] = []
    response = upload(client, content=content)
    while response.status_code in (302, 303):
        hops.append(response.headers["location"])
        response = client.get(response.headers["location"], follow_redirects=False)
    return hops


def landing(engine) -> str:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        return landing_for(sess, trader)


def the_import(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Import.id).order_by(m.Import.id.desc())).first()


def test_a_clean_first_upload_goes_to_home(client):
    assert sent_to(client, CLEAN) == "/"


def test_a_clean_first_upload_reaches_home_through_neither_the_guess_nor_the_reveal(client):
    hops = walked_through(client, CLEAN)
    assert hops == ["/"]
    assert not [h for h in hops if h.startswith(THE_WALK)]
    assert client.get("/").status_code == 200


def test_a_clean_first_upload_through_htmx_continues_to_home(client):
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/upload").text).group(1)
    r = client.post(
        "/upload",
        data={"csrf_token": csrf},
        files={"file": ("tradebook.csv", CLEAN, "text/csv")},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )
    assert r.status_code == 200
    assert 'href="/">Continue</a>' in r.text


def test_a_row_that_could_not_be_read_sends_him_to_the_import_check(client, engine):
    assert sent_to(client, UNREADABLE) == f"/imports/{the_import(engine)}"


def test_a_suspected_duplicate_sends_him_to_the_import_check(client, engine):
    assert sent_to(client, DUPLICATED) == f"/imports/{the_import(engine)}"


def test_charges_that_could_not_be_worked_out_send_him_to_the_import_check(client, engine):
    assert sent_to(client, BEFORE_THE_RATE_TABLE) == f"/imports/{the_import(engine)}"


def test_the_import_check_has_one_button_and_it_goes_to_home(client, engine):
    upload(client, content=DUPLICATED)
    page = client.get(f"/imports/{the_import(engine)}").text
    assert '<a class="btn btn--primary btn--block" href="/">See your record</a>' in page
    assert 'href="/guess"' not in page


def test_a_trader_with_a_clean_first_record_lands_on_home(client, engine):
    upload(client, content=CLEAN)
    assert landing(engine) == "/"


def test_a_trader_whose_record_needs_him_lands_on_its_import_check(client, engine):
    upload(client, content=DUPLICATED)
    assert landing(engine) == f"/imports/{the_import(engine)}"


def test_neither_landing_goes_through_the_guess_or_the_reveal(client, engine):
    upload(client, content=CLEAN)
    assert not landing(engine).startswith(THE_WALK)


def test_a_second_upload_still_shows_what_moved(client, engine):
    upload(client, content=CLEAN)
    second = upload(client, content=_two_days())
    assert second.headers["location"] == f"/imports/{the_import(engine)}"


def test_a_file_that_rebuilt_no_trade_still_goes_to_its_import_check(client, engine):
    r = upload(client, content=b"Symbol,Realised P&L\nWIDGETOIL,1500.00\n")
    assert r.headers["location"] == f"/imports/{the_import(engine)}"


def test_the_charges_page_reached_from_an_import_check_that_needs_him_goes_home(client, engine):
    upload(client, content=UNREADABLE)
    review = client.get(f"/imports/{the_import(engine)}").text
    offered = re.search(r'href="(/imports/\d+/charges)"', review)
    assert offered, "the import check offers no way to add charges"
    page = client.get(offered.group(1)).text
    assert 'href="/guess"' not in page
    assert re.search(r'<a class="btn[^"]*" href="/">(See your record|Skip this step)</a>', page)


ACCOUNTED = "Every row is accounted for on the next screen."


def htmx_read(client, content: bytes) -> str:
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/upload").text).group(1)
    return client.post(
        "/upload",
        data={"csrf_token": csrf},
        files={"file": ("tradebook.csv", content, "text/csv")},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    ).text


def test_the_read_screen_does_not_promise_a_next_screen_of_rows_when_the_next_is_home(client):
    page = htmx_read(client, CLEAN)
    assert 'href="/">Continue</a>' in page
    assert ACCOUNTED not in page


def test_the_read_screen_keeps_its_line_word_for_word_when_the_next_is_the_import_check(client):
    page = htmx_read(client, UNREADABLE)
    assert re.search(r'href="/imports/\d+">Continue</a>', page)
    assert ACCOUNTED in page
