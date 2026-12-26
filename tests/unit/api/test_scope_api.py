"""TICKET-1347: Scope API v1. A desk's own system sends a broker file with an account's key and
reads that account's figures back as JSON; the key is made and revoked with a tap on /account.

The file is data/fixtures/duplicates/clean.csv, made up. Its figures, worked by hand before the
run (a row's Trade Value is quantity x price, so the quantity is in units):

    WIDGETOIL 19 NOV 5000 CALL  bought 100 at 52.00, sold at 52.15   100 x 0.15 = +15
    WIDGETOIL 19 NOV 5000 CALL  bought 200 at 51.90, sold at 52.05   200 x 0.15 = +30

    two option trades, both winners, no stock, ETF or futures trade: +45 before charges.

Scope counts this file's charges from its own rate table, so the result the pages show is after
them, and lower; the API says both, and that charges are counted. Its sentence is the one the
account's home page says.

Decisions on the ticket (rikk, 20 Dec 2026, and this build): the docs live on plusev.in/developers;
a delete removes every file of the account and everything built from them, and keeps the
account, its consent and its keys, because each upload is read together with the files before it.
"""

from __future__ import annotations

import hashlib
import re

from sqlalchemy import func, select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, PNL, another_trader

CLEAN = DUPES / "clean.csv"
KEY = re.compile(r"\bscope_[A-Za-z0-9_-]{40,}")


def make_key(trader) -> str:
    """A tap on Make a new key, by the signed-in trader; the key, read off the page."""
    page = trader.post("/account/api-keys", data={"csrf_token": token_for(trader)})
    assert page.status_code == 200
    found = KEY.findall(page.text)
    assert len(set(found)) == 1, "the new key is shown once, whole"
    return found[0]


def api(caller, key: str | None):
    """The desk's system: the folder's client with no cookie at all, only the key."""
    caller.cookies.clear()
    caller.headers.pop("Authorization", None)
    if key is not None:
        caller.headers["Authorization"] = f"Bearer {key}"
    return caller


def send(caller, path: str = "/api/v1/tradebooks", **params):
    return caller.post(
        path, params=params, files={"file": ("tradebook.csv", CLEAN.read_bytes(), "text/csv")}
    )


def count(engine, model, trader_login: str = worlds.LOGIN_ID) -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == trader_login)).one()
        return sess.scalar(
            select(func.count()).select_from(model).where(model.trader_id == trader.id)
        )


# ---------- 1. the key: one tap makes it, shown once, kept only as its hash; one tap revokes


def test_a_tap_makes_a_key_shown_once_and_kept_only_as_its_hash(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    key = make_key(trader)
    with make_session(engine) as sess:
        row = sess.scalars(select(m.ApiKey)).one()
        assert row.key_hash == hashlib.sha256(key.encode()).hexdigest()
        assert key not in " ".join(str(v) for v in vars(row).values())
    later = trader.get("/account").text
    assert key not in later  # shown once
    assert key[:10] in later  # its start names it in the list


def test_the_page_that_shows_a_new_key_is_never_cached(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    page = trader.post("/account/api-keys", data={"csrf_token": token_for(trader)})
    assert KEY.search(page.text)
    assert page.headers["Cache-Control"] == "no-store"


def test_a_revoked_key_is_refused_from_the_next_call(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    key = make_key(trader)
    assert api(client, key).get("/api/v1/report").status_code != 401
    with make_session(engine) as sess:
        key_id = sess.scalars(select(m.ApiKey.id)).one()
    trader.post(f"/account/api-keys/{key_id}/revoke", data={"csrf_token": token_for(trader)})
    refused = api(client, key).get("/api/v1/report")
    assert refused.status_code == 401
    assert refused.json() == {
        "error": "This key is not valid. Make a new one on your Scope account page."
    }


def test_the_account_page_offers_the_key_and_links_the_docs(engine, client):
    page = worlds.client_of(worlds.TRADER, engine).get("/account").text
    assert "API keys" in page
    assert 'action="/account/api-keys"' in page
    assert 'href="https://plusev.in/developers"' in page


# ---------- 2. send a file: read into the key's own account, the web upload's path


def test_a_file_sent_with_the_key_is_read_into_that_account(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    sent = send(api(client, make_key(trader)))
    assert sent.status_code == 201
    body = sent.json()
    assert body["trades"] == 2 and body["rows_in"] == 4 and body["kept"] is True
    assert body["report"].endswith("/api/v1/report")
    assert count(engine, m.Import) == 1


def test_the_same_file_again_is_refused_as_the_web_refuses_it(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    caller = api(client, make_key(trader))
    send(caller)
    again = send(caller)
    assert again.status_code == 409
    assert set(again.json()) == {"error"}
    assert count(engine, m.Import) == 1


def test_a_file_scope_cannot_read_yet_asks_for_its_columns_once_in_scope(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    unread = api(client, make_key(trader)).post(
        "/api/v1/tradebooks", files={"file": ("pnl.csv", PNL, "text/csv")}
    )
    assert unread.status_code == 409
    assert "confirm its columns once" in unread.json()["error"]
    assert count(engine, m.Import) == 0


def test_an_account_without_consent_is_sent_to_give_it_on_the_web(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    key = make_key(trader)
    with make_session(engine) as sess:
        sess.execute(m.ConsentEvent.__table__.delete())
        sess.commit()
    refused = send(api(client, key))
    assert refused.status_code == 403
    assert "consent" in refused.json()["error"]


# ---------- 3. the report: the account's figures as JSON, the same the pages show


def test_the_report_answers_the_figures_worked_by_hand(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    caller = api(client, make_key(trader))
    send(caller)
    report = caller.get("/api/v1/report")
    assert report.status_code == 200
    r = report.json()
    assert r["result_before_charges"] == 45
    assert r["charges_counted"] is True and r["result"] < 45
    assert r["trades"] == 2
    assert r["options"] == {"net": r["result"], "trades": 2}
    assert r["stocks_etfs_futures"] == {"net": 0, "trades": 0}
    # The verdict sentence left Home for Scope home; changed by hand (Scope's first page as one
    # story, 26 Dec 2026): Scope home says the result in one line, the report's own result.
    home = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", trader.get("/mirror").text))
    assert r["sentence"].startswith("Your option trades ")
    came = "made" if r["result"] > 0 else "lost"
    assert f"Your trades {came} ₹{abs(int(r['result'])):,}." in home  # cut toward zero
    assert r["facts"], "every fact of the report, each with its figure and link"
    for fact in r["facts"]:
        assert set(fact) >= {"chapter", "key", "title", "figure", "says", "state", "url"}
        assert fact["url"].endswith(f"/mirror/fact/{fact['key']}")


def test_a_report_before_any_file_says_so(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    empty = api(client, make_key(trader)).get("/api/v1/report")
    assert empty.status_code == 404
    assert set(empty.json()) == {"error"}


# ---------- delete: after the figures, or everything at any time


def test_delete_after_answers_the_figures_and_keeps_nothing(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    key = make_key(trader)
    sent = send(api(client, key), delete="after")
    assert sent.status_code == 200
    body = sent.json()
    assert body["kept"] is False
    assert body["report"]["result_before_charges"] == 45
    for model in (m.Import, m.RawFile, m.Journal, m.TradingDayVersion):
        assert count(engine, model) == 0, model.__tablename__
    with make_session(engine) as sess:  # a trade row names its import, not its account
        assert sess.scalar(select(func.count()).select_from(m.Trip)) == 0
    assert count(engine, m.ApiKey) == 1  # the account, its consent and its key stay
    assert count(engine, m.ConsentEvent) > 0
    assert api(client, key).get("/api/v1/report").status_code == 404


def test_delete_removes_every_file_and_keeps_the_account(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    caller = api(client, make_key(trader))
    send(caller)
    gone = caller.delete("/api/v1/tradebooks")
    assert gone.status_code == 200
    assert gone.json() == {"deleted": True}
    assert count(engine, m.Import) == 0 and count(engine, m.RawFile) == 0
    assert count(engine, m.ApiKey) == 1


# ---------- 4. what a key never gets


def test_no_key_or_a_wrong_key_is_refused_in_json(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    make_key(trader)
    for caller in (api(client, None), api(client, "scope_not-a-real-key")):
        refused = caller.get("/api/v1/report")
        assert refused.status_code == 401
        assert set(refused.json()) == {"error"}


def test_a_key_never_reads_another_accounts_record(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    key = make_key(trader)
    another_trader(trader, engine, "other")  # has a file; this account has none
    assert api(client, key).get("/api/v1/report").status_code == 404
    assert api(client, key).delete("/api/v1/tradebooks").json() == {"deleted": True}
    assert count(engine, m.Import, "other") == 1  # the other account's file is untouched


def test_the_web_pages_still_ask_for_a_session_not_a_key(engine, client):
    trader = worlds.client_of(worlds.TRADER, engine)
    key = make_key(trader)
    page = api(client, key).get("/account", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login"
