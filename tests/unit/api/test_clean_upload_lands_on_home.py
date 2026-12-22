"""TICKET-1255: after a clean first upload he lands on home; the import check shows only
when it needs something from him.

Clean means: no row set aside as unreadable and no suspected duplicate (1325 took charges
out: a trade Scope's own rate table cannot price is Scope's gap, ruled 19 Dec 2026, and its
tests are in test_clean_means_nothing_to_ask.py). A clean first record goes from "Upload" to
home with only the reading in between; either of the two sends him to the import check
first, whose one button goes to home. Neither path goes through the guess or the reveal.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.api.routes_identity import landing_for
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, _two_days, the_import, upload

CLEAN = (DUPES / "clean.csv").read_bytes()
ROW = (
    "2026-10-14,15:00:00,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,Commodity,100,{price},,Traded"
)
UNREADABLE = CLEAN + (ROW.format(price="") + "\n").encode()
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


def test_a_clean_first_upload_goes_to_home(client):
    assert sent_to(client, CLEAN) == "/"


def test_a_clean_first_upload_reaches_home_through_neither_the_guess_nor_the_reveal(client):
    hops = walked_through(client, CLEAN)
    assert hops == ["/"]
    assert not [h for h in hops if h.startswith(THE_WALK)]
    assert client.get("/").status_code == 200


def test_a_row_that_could_not_be_read_sends_him_to_the_import_check(client, engine):
    assert sent_to(client, UNREADABLE) == f"/imports/{the_import(engine)}"


def test_a_suspected_duplicate_sends_him_to_the_import_check(client, engine):
    assert sent_to(client, DUPLICATED) == f"/imports/{the_import(engine)}"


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


# The browser posts the upload through htmx (upload.html), so this is the path he takes. 1255
# sent the plain post home but left the htmx answer on the read screen with a Continue
# button pointing home: a stop with nothing to read on it. 1373 sends htmx home too.

READ = "Your file is read."
ACCOUNTED = "Every row is accounted for on the next screen."


def htmx_upload(client, content: bytes):
    csrf = token_for(client)
    return client.post(
        "/upload",
        data={"csrf_token": csrf},
        files={"file": ("tradebook.csv", content, "text/csv")},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )


def test_a_clean_first_upload_through_htmx_goes_straight_to_home(client, engine):
    r = htmx_upload(client, CLEAN)
    assert r.status_code == 200
    assert r.headers.get("HX-Redirect") == "/"
    assert READ not in r.text and "Continue" not in r.text
    with make_session(engine) as sess:
        imp = sess.get(m.Import, the_import(engine))
        assert imp.rows_parsed == imp.rows_in, "the fixture is clean: every row read"


def test_an_htmx_upload_with_a_row_set_aside_still_shows_the_read_screen_then_the_check(
    client, engine
):
    r = htmx_upload(client, UNREADABLE)
    assert "HX-Redirect" not in r.headers
    assert READ in r.text
    assert f'href="/imports/{the_import(engine)}">Continue</a>' in r.text
    assert ACCOUNTED in r.text


def test_an_htmx_upload_with_a_suspected_duplicate_still_shows_the_read_screen(client, engine):
    r = htmx_upload(client, DUPLICATED)
    assert "HX-Redirect" not in r.headers
    assert READ in r.text
    assert f'href="/imports/{the_import(engine)}">Continue</a>' in r.text


def test_an_htmx_second_upload_still_shows_the_read_screen(client, engine):
    upload(client, content=CLEAN)
    r = htmx_upload(client, _two_days())
    assert "HX-Redirect" not in r.headers
    assert READ in r.text
    assert f'href="/imports/{the_import(engine)}">Continue</a>' in r.text


def test_an_htmx_upload_of_a_file_with_columns_scope_does_not_know_goes_to_its_check(
    client, engine
):
    r = htmx_upload(client, b"Symbol,Realised P&L\nWIDGETOIL,1500.00\n")
    assert r.headers.get("HX-Redirect") == f"/imports/{the_import(engine)}"
