"""TICKET-1402: the Account page as one story, built from the prototype (epic TICKET-1401).

Gate 1: no account chip (the broker shows once, in "Your brokers"); "Your account" with
"{name} · signed in as {login id}"; then Home's blue hero (its own partial, TICKET-1403); then
"Your brokers" (the your_accounts.for_trader rows: logo, name, masked account, "Connected" or
"Uploaded tradebook", its state, Fetch now / Add missing trades / Disconnect where each applies)
beside "Your uploads" (newest five: date, rows, trades, Open).
Gate 2: then the data and settings partial (TICKET-1404), then "For developers: API keys" folded
in a <details>, with the key list, make and revoke forms inside it.
Gate 5: every route the old page linked to still answers.
Review of 23 Dec (rikk): the empty states in the prototype's words, a 44 px tap for every link and
button on the page, and the read-again offer kept when his record's upload is older than the
newest five.

The rows' words are read from your_accounts and broker_chip, the modules that say them, so a
change of wording there does not break this page's test. Every login, key and file is made up.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from services.production.api import broker_chip, your_accounts
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from tests.helpers import worlds
from tests.helpers.account_chip import CHIP
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.read_again import upload_older

DHAN_ID = "1000000001"


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _read(fragment: str) -> str:
    """The words as read, a link's own words in its sentence (no space where its tag was)."""
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def _account(client) -> str:
    page = client.get("/account")
    assert page.status_code == 200
    return page.text


def _main(page: str) -> str:
    found = re.search(r"<main\b.*?</main>", page, flags=re.S)
    assert found, "the page has a <main>"
    return found.group(0)


def _section(page: str, css: str) -> str:
    found = re.search(rf'<section class="[^"]*\b{css}\b[^"]*".*?</section>', page, flags=re.S)
    assert found, f"a section .{css}"
    return found.group(0)


def _at(page: str, pattern: str) -> int:
    found = re.search(pattern, page)
    assert found, f"{pattern} is on the page"
    return found.start()


def _broker_rows(brokers: str) -> list[str]:
    return re.split(r'(?=<div class="ax-broker")', brokers)[1:]


def _trader(engine) -> m.Trader:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()


def _rows(engine) -> tuple[your_accounts.Row, ...]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        return your_accounts.for_trader(sess, trader).rows


def _connect_dhan(client) -> None:
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:300]


def _more_uploads(engine, count: int) -> list[int]:
    """Copies of his one upload as later uploads, each a day newer with its own counts, so the
    list has more than five to choose from. Returns every upload's id, newest first."""
    with make_session(engine) as sess:
        first = sess.scalars(select(m.Import).order_by(m.Import.id)).first()
        assert first is not None
        columns = [c.name for c in m.Import.__table__.columns if c.name != "id"]
        for n in range(1, count + 1):
            copy = m.Import(**{c: getattr(first, c) for c in columns})
            copy.created_at = first.created_at + timedelta(days=n)
            copy.rows_in = (first.rows_in or 0) + n
            sess.add(copy)
        sess.commit()
        return list(sess.scalars(select(m.Import.id).order_by(m.Import.id.desc())))


# ---------- gate 1: the frame, the title and its order ----------


def test_the_page_draws_no_account_chip(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    page = _account(client)
    assert CHIP.search(page) is None
    assert 'class="account-chip' not in page


def test_the_page_is_homes_wide_page(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    page = _account(client)
    assert re.search(r'<main class="[^"]*\bhs-body\b', page)
    assert re.search(r'<div class="[^"]*\bhs\b[^"]*\bax\b', _main(page))


def test_the_title_says_whose_account_and_who_is_signed_in(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    trader = _trader(engine)
    main = _main(_account(client))
    header = re.search(r'<header class="ax-title">.*?</header>', main, flags=re.S)
    assert header
    assert re.search(r'<h1 class="title">\s*Your account\s*</h1>', header.group(0))
    assert f"{trader.display_name} · signed in as {trader.login_id}" in _text(header.group(0))


def test_the_story_runs_title_hero_brokers_uploads_settings_then_api_keys(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    main = _main(_account(client))
    order = [
        _at(main, r'<header class="ax-title">'),
        _at(main, r'<section class="[^"]*\bhs-ap\b[^"]*\bax-hero\b'),
        _at(main, r'<section class="[^"]*\bax-brokers\b'),
        _at(main, r'<section class="[^"]*\bax-uploads\b'),
        _at(main, r'<section class="[^"]*\bax-settings\b'),
        _at(main, r'<details class="ax-dev"'),
    ]
    assert order == sorted(order)


def test_brokers_and_uploads_share_one_row(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    main = _main(_account(client))
    row = re.search(
        r'<div class="ax-row">\s*<section class="[^"]*\bax-brokers\b.*?</section>\s*'
        r'<section class="[^"]*\bax-uploads\b.*?</section>\s*</div>',
        main,
        flags=re.S,
    )
    assert row, "Your brokers and Your uploads are the two cards of one row"
    assert "Your brokers" in _text(_section(row.group(0), "ax-brokers"))
    assert "Your uploads" in _text(_section(row.group(0), "ax-uploads"))


# ---------- gate 1: Your brokers ----------


def test_your_brokers_heads_its_card_with_add_one(client):
    brokers = _section(_main(_account(client)), "ax-brokers")
    assert re.search(r'<h2 class="card-title"[^>]*>Your brokers</h2>', brokers)
    assert re.search(r'<a class="link" href="/connect">Add one ›</a>', brokers)
    assert 'id="accounts"' in brokers  # the consent's "your settings" link lands here


def test_an_uploaded_tradebook_row(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    (row,) = _rows(engine)
    assert row.kind == "uploaded"
    brokers = _section(_main(_account(client)), "ax-brokers")
    (drawn,) = _broker_rows(brokers)
    assert 'class="broker-logo' in drawn
    words = _text(drawn)
    assert row.broker.name in words
    assert your_accounts.UPLOADED_BOOK in words
    assert row.state in words
    assert f'href="{html_lib.escape(row.add_missing_href)}">{your_accounts.ADD_MISSING}</a>' in (
        drawn
    )
    assert broker_chip.FETCH_NOW not in words
    assert broker_chip.DISCONNECT_YES not in words


def test_the_broker_card_never_repeats_the_connect_link(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    (row,) = _rows(engine)
    brokers = _section(_main(_account(client)), "ax-brokers")
    if row.connect_href:
        assert f'href="{row.connect_href}"' not in brokers
    assert your_accounts.CONNECT.format(broker=row.broker.name) not in _text(brokers)


def test_a_connected_broker_row_offers_fetch_now_and_disconnect(client, engine):
    _connect_dhan(client)
    rows = [r for r in _rows(engine) if r.kind == "connected"]
    assert len(rows) == 1
    row = rows[0]
    brokers = _section(_main(_account(client)), "ax-brokers")
    drawn = next(d for d in _broker_rows(brokers) if your_accounts.CONNECTED in _text(d))
    words = _text(drawn)
    assert row.broker.name in words
    assert row.account and row.account in words  # masked, as the rows give it
    assert DHAN_ID not in words
    assert row.state in words
    assert row.sync, "a fresh connection can fetch now"
    fetch = re.search(rf'<form [^>]*action="{row.where}/fetch".*?</form>', drawn, flags=re.S)
    assert fetch, "Fetch now posts to the broker's fetch, as the row did"
    assert broker_chip.FETCH_NOW in _text(fetch.group(0))
    assert 'name="back" value="/account"' in fetch.group(0)
    assert f'href="{row.disconnect_href}">{broker_chip.DISCONNECT_YES}</a>' in drawn
    assert your_accounts.ADD_MISSING in words


# ---------- gate 1: Your uploads ----------


def test_your_uploads_lists_the_newest_five(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    ids = _more_uploads(engine, 6)
    uploads = _section(_main(_account(client)), "ax-uploads")
    assert re.search(r'<h2 class="card-title"[^>]*>Your uploads</h2>', uploads)
    shown = [int(i) for i in re.findall(r'href="/imports/(\d+)">Open</a>', uploads)]
    assert shown == ids[:5]


def test_an_upload_says_its_date_rows_and_trades(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        rows, trades, imp_id = imp.rows_in, imp.trips_reconstructed, imp.id
    uploads = _section(_main(_account(client)), "ax-uploads")
    (line,) = re.findall(r'<li class="ax-up__row">.*?</li>', uploads, flags=re.S)
    words = _text(line)
    assert f"{rows:,} rows · {trades:,} trades" in words
    assert re.search(r"\d{2} \w{3} \d{4}", words), "the upload's date, with its year"
    assert f'<a class="link" href="/imports/{imp_id}">Open</a>' in line


def test_with_nothing_uploaded_both_cards_say_so(client):
    main = _main(_account(client))
    brokers = _section(main, "ax-brokers")
    assert "None yet. Connect a broker or upload a tradebook." in _read(brokers)
    assert re.search(
        r'<a class="link" href="/connect">Connect a broker</a> or '
        r'<a class="link" href="/upload\?mode=upload">upload a tradebook</a>\.',
        brokers,
    )
    assert client.get("/connect").status_code == 200
    assert client.get("/upload?mode=upload").status_code == 200
    assert "No uploads yet." in _text(_section(main, "ax-uploads"))
    assert "Nothing" not in _text(brokers) + _text(_section(main, "ax-uploads"))


def test_the_read_again_offer_stays_when_his_upload_is_older_than_the_newest_five(
    client, engine, monkeypatch
):
    """Six uploads, the one his record reads the oldest and read by older code: the five
    newest are listed, then that one with its offer to read it again."""
    assert upload_older(client, monkeypatch).status_code == 303
    ids = _more_uploads(engine, 5)  # copies carry no trades, so his record reads the oldest
    oldest = ids[-1]
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        current = loader.current_import(sess, trader)
        assert current is not None and current.id == oldest
    uploads = _section(_main(_account(client)), "ax-uploads")
    shown = [int(i) for i in re.findall(r'href="/imports/(\d+)">Open</a>', uploads)]
    assert shown == [*ids[:5], oldest]
    offers = re.findall(r'<form class="account__read-again" [^>]*action="([^"]+)"', uploads)
    assert offers == [f"/imports/{oldest}/read-again"]
    assert "Read this file again" in _text(uploads)


# ---------- gate 2: settings, then API keys folded ----------


def test_api_keys_are_folded_under_for_developers(client):
    main = _main(_account(client))
    dev = re.search(r'<details class="ax-dev"[^>]*>.*?</details>', main, flags=re.S)
    assert dev
    assert re.search(r"<summary[^>]*>\s*For developers: API keys\s*</summary>", dev.group(0))
    assert " open" not in dev.group(0).split(">", 1)[0]
    assert re.search(r'<form method="post" action="/account/api-keys">', dev.group(0))
    assert "Make a new key" in dev.group(0)
    assert main.count('action="/account/api-keys"') == 1  # the one make form, inside the fold


def test_a_new_key_opens_the_fold_with_the_key_and_its_revoke_form_inside(client):
    made = client.post("/account/api-keys", data={"csrf_token": token_for(client)})
    assert made.status_code == 200
    main = _main(made.text)
    dev = re.search(r'<details class="ax-dev"[^>]*>.*?</details>', main, flags=re.S)
    assert dev
    assert re.match(r'<details class="ax-dev"[^>]*\bopen\b', dev.group(0))
    assert 'aria-label="Your new API key"' in dev.group(0)
    assert re.search(r'action="/account/api-keys/\d+/revoke"', dev.group(0))
    assert not re.search(r'action="/account/api-keys/\d+/revoke"', main.replace(dev.group(0), ""))


def test_settings_sit_after_the_first_row_and_before_the_fold(client):
    main = _main(_account(client))
    settings = _section(main, "ax-settings")
    assert main.index(settings) > main.index('<section class="card ax-uploads')
    assert main.index(settings) < main.index('<details class="ax-dev"')


# ---------- gate 5: every route the old page linked to still answers ----------

LINKED = ("/connect", "/upload", "/settings/consent", "/account/delete", "/budget")


def test_every_route_the_old_page_linked_to_still_answers(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    main = _main(_account(client))
    with make_session(engine) as sess:
        imp_id = sess.scalars(select(m.Import.id)).one()
    for href in (*LINKED, f"/imports/{imp_id}"):
        assert re.search(rf'href="{re.escape(href)}["?#]', main), f"the page links {href}"
        assert client.get(href).status_code == 200, href
    assert 'action="/logout"' in main
    assert 'action="/account/api-keys"' in main
    made = client.post("/account/api-keys", data={"csrf_token": token_for(client)})
    assert made.status_code == 200
    out = client.post("/logout", data={"csrf_token": token_for(client)}, follow_redirects=False)
    assert out.status_code == 303


# ---------- review: every tap is 44 px ----------

TAPS = (
    ".ax-head .link",  # Add one ›
    ".ax-broker__acts .link",  # Add missing trades, Disconnect
    ".ax-linkbtn",  # Fetch now
    ".ax-up__row .link",  # Open
    ".ax-dev summary",  # For developers: API keys
)


def _rules(css: str) -> list[tuple[list[str], str]]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        ([part.strip() for part in selectors.split(",")], body)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    ]


def test_every_link_and_button_on_the_page_is_a_44_px_tap():
    css = Path("services/production/api/static/css/pages/account.css").read_text(encoding="utf-8")
    tall = {
        selector
        for selectors, body in _rules(css)
        if "min-height: var(--tap-min)" in body
        for selector in selectors
    }
    assert set(TAPS) <= tall, set(TAPS) - tall
    tokens = Path("services/production/api/static/css/tokens.css").read_text(encoding="utf-8")
    assert "--tap-min: 44px;" in tokens


def test_a_broker_rows_wrapped_links_keep_their_taps_apart():
    """A tap is 44 px round a 20 px line, so two wrapped lines need the difference between them."""
    css = Path("services/production/api/static/css/pages/account.css").read_text(encoding="utf-8")
    (body,) = [body for selectors, body in _rules(css) if selectors == [".ax-broker__acts"]]
    assert "gap: calc(var(--tap-min) - 20px) var(--space-4);" in body


def test_each_tap_on_the_page_is_one_of_the_tall_ones(engine):
    """The page's links and buttons in its two cards and the fold carry the classes above."""
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    main = _main(_account(client))
    assert re.search(r'<div class="ax-head">.*?<a class="link" href="/connect">Add one ›</a>', main)
    brokers = _section(main, "ax-brokers")
    acts = re.search(r'<div class="ax-broker__acts">.*?</div>', brokers, flags=re.S)
    assert acts and f">{your_accounts.ADD_MISSING}</a>" in acts.group(0)
    assert re.search(
        r'<li class="ax-up__row">.*?<a class="link" href="/imports/\d+">Open</a>', main
    )
    assert re.search(r'<details class="ax-dev"[^>]*>\s*<summary>', main)
