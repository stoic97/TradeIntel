"""TICKET-1404: Account's "Your data" in the door's own signed words, and Settings that say what
they do (epic TICKET-1401).

Gate 1: "Your data" lists, each with a tick, exactly the door's two signed lines, read from
door.LINES and never retyped; then "What you agreed to ›" (/settings/consent) and "Delete
everything ›" (/account/delete, in the loss colour). No other promise; nothing says "read-only".
Gate 2: Settings: "Most you'd lose on one trade" opens /budget. Not set: the not-set line. Set:
his latest number (routes_budget._latest), as /budget's own history shows it, and "see which of
your trades lost more than that".
Gate 3: "Sign out" (the /logout form) in Settings, and the recovery email (TICKET-1384) in the
same card.
Gate 4: the words of gate 2 describe what /budget shows: with no number, its "Try a number
against your own losses" read (trades that lost more than the number, and the part past it);
with one, the trades that lost more than his number.

Every login, number and file is made up.
"""

from __future__ import annotations

import dataclasses
import html as html_lib
import re
from pathlib import Path

from sqlalchemy import select

from services.production.api import door, your_accounts
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

CSS = Path("services/production/api/static/css/pages/account.css")
NOT_SET = (
    "Not set yet. Tell Scope your limit, and it shows how many of your trades lost more than it, "
    "and what the part past it came to."
)  # signed by rikk on the ticket, 23 Dec
CSS_BLOCK = "/* Account data and settings */"
SET_TAIL = " · see which of your trades lost more than that"
SIGNED = (door.LINES[1], door.LINES[3])  # the door's two data lines, read where they are said


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _main(page: str) -> str:
    found = re.search(r"<main\b.*?</main>", page, flags=re.S)
    assert found, "the page has a <main>"
    return found.group(0)


def _section(page: str, css: str) -> str:
    found = re.search(rf'<section class="[^"]*\b{css}\b[^"]*".*?</section>', page, flags=re.S)
    assert found, f"a section .{css}"
    return found.group(0)


def _account(client) -> str:
    page = client.get("/account")
    assert page.status_code == 200
    return _main(page.text)


def _declare(client, value: str, unit: str = "INR", capital: str = "") -> None:
    answer = client.post(
        "/budget",
        data={
            "csrf_token": token_for(client),
            "value": value,
            "unit": unit,
            "capital_amount": capital,
            "effective_from": "2024-01-01",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:300]


def _setting(main: str) -> tuple[str, str, str]:
    """The one setting row: its address, its name, and what it says."""
    settings = _section(main, "ax-settings")
    row = re.search(r'<a class="ax-setting" href="([^"]+)">(.*?)</a>', settings, flags=re.S)
    assert row, "Settings has its setting row"
    key = re.search(r'<span class="ax-setting__k">(.*?)</span>', row.group(2), flags=re.S)
    value = re.search(r'<span class="ax-setting__v">(.*?)</span></span>', row.group(2), flags=re.S)
    assert key and value
    return row.group(1), _text(key.group(1)), _text(value.group(1))


def _history_numbers(client) -> list[str]:
    """Each number as /budget's own history table shows it, newest first."""
    page = client.get("/budget").text
    return [_text(c) for c in re.findall(r'<td class="table__num">(.*?)</td>', page, flags=re.S)]


def _mail_on(client):
    state = client.app.state
    state.settings = dataclasses.replace(
        state.settings, resend_api_key="re_made_up_key", public_url="https://scope.example.test"
    )
    return client


# ---------- gate 1: Your data ----------


def test_your_data_is_a_card_beside_settings(client):
    main = _account(client)
    row = re.search(
        r'<div class="ax-row">\s*<section class="[^"]*\bax-data\b.*?</section>\s*'
        r'<section class="[^"]*\bax-settings\b.*?</section>\s*</div>',
        main,
        flags=re.S,
    )
    assert row, "Your data and Settings are the two cards of one row"
    assert re.search(r'<h2 class="card-title"[^>]*>Your data</h2>', _section(main, "ax-data"))
    assert re.search(r'<h2 class="card-title"[^>]*>Settings</h2>', _section(main, "ax-settings"))


def test_your_data_lists_exactly_the_doors_two_signed_lines(client):
    data = _section(_account(client), "ax-data")
    promises = re.search(r'<ul class="ax-promises">(.*?)</ul>', data, flags=re.S)
    assert promises
    assert [_text(li) for li in re.findall(r"<li>(.*?)</li>", promises.group(1), flags=re.S)] == (
        list(SIGNED)
    )
    assert data.count("<li") == 2  # no other promise


def test_your_data_reads_the_door_and_follows_it(client, monkeypatch):
    """A change to the door's lines (as TICKET-1415 will make) reaches this card with no edit."""
    made_up = ("Line zero.", "A made-up first line.", "Line two.", "A made-up third line.")
    monkeypatch.setattr(door, "LINES", made_up)
    data = _section(_account(client), "ax-data")
    assert [_text(li) for li in re.findall(r"<li>(.*?)</li>", data, flags=re.S)] == [
        made_up[1],
        made_up[3],
    ]


def test_each_line_has_a_tick():
    css = CSS.read_text(encoding="utf-8")
    block = css.split(CSS_BLOCK, 1)
    assert len(block) == 2, "the stylesheet has the data and settings block"
    tick = re.search(r"\.ax-promises li::before\s*\{([^}]*)\}", block[1])
    assert tick and 'content: "✓"' in tick.group(1)


def test_your_data_links_what_you_agreed_to_then_delete_everything_in_the_loss_colour(client):
    data = _section(_account(client), "ax-data")
    agreed = '<a class="link" href="/settings/consent">What you agreed to ›</a>'
    delete = '<a class="link ax-danger" href="/account/delete">Delete everything ›</a>'
    assert agreed in data and delete in data
    assert data.index(agreed) < data.index(delete)
    css = CSS.read_text(encoding="utf-8").split(CSS_BLOCK, 1)[1]
    danger = re.search(r"\.ax-danger\s*\{([^}]*)\}", css)
    assert danger and "var(--color-loss)" in danger.group(1)


def test_your_datas_two_links_are_44_px_taps_as_the_pages_others_are():
    """The page's review (1402) made every link a 44 px tap; Settings' row is taller already, and
    Sign out is the kit's text button, which is a tap's height."""
    css = CSS.read_text(encoding="utf-8").split(CSS_BLOCK, 1)[1]
    rule = re.search(r"\.ax-data__links \.link\s*\{([^}]*)\}", css)
    assert rule and "min-height: var(--tap-min)" in rule.group(1)
    kit = Path("services/production/api/static/css/components.css").read_text(encoding="utf-8")
    text_button = re.search(r"\.btn--text\s*\{([^}]*)\}", kit)
    assert text_button and "min-height: var(--tap-min)" in text_button.group(1)


def test_nothing_on_the_page_says_read_only(client):
    assert "read-only" not in _text(_account(client)).lower()
    assert "read only" not in _text(_account(client)).lower()


# ---------- gate 2: Most you'd lose on one trade ----------


def test_not_set_says_what_telling_it_would_show(client):
    href, key, value = _setting(_account(client))
    assert href == "/budget"
    assert key == "Most you'd lose on one trade"
    assert value == NOT_SET


def test_set_in_rupees_shows_his_number_as_the_budget_page_does(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _declare(client, "500")
    (shown,) = _history_numbers(client)
    href, key, value = _setting(_account(client))
    assert (href, key) == ("/budget", "Most you'd lose on one trade")
    assert value == shown + SET_TAIL
    assert "500" in shown


def _line_from_your_accounts(engine) -> str:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        return your_accounts.most_you_lose(sess, trader)


def test_the_line_arrives_finished_from_your_accounts(engine):
    """The template prints the line as given: no .format() or arithmetic on the page."""
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    assert _line_from_your_accounts(engine) == NOT_SET == your_accounts.NOT_SET
    _declare(client, "500")
    assert _setting(_account(client))[2] == _line_from_your_accounts(engine)
    source = Path("services/production/api/templates/account/_data_settings.html").read_text(
        encoding="utf-8"
    )
    assert ".format(" not in source and "% of" not in source


def test_set_as_a_percentage_shows_it_as_he_gave_it(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _declare(client, "2", unit="PCT", capital="100000")
    (shown,) = _history_numbers(client)
    assert "%" in shown
    assert _setting(_account(client))[2] == shown + SET_TAIL


def test_it_shows_his_latest_number(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _declare(client, "500")
    _declare(client, "800")
    newest, older = _history_numbers(client)
    value = _setting(_account(client))[2]
    assert value == newest + SET_TAIL
    assert older not in value


# ---------- gate 3: Sign out and the recovery email, in Settings ----------


def test_sign_out_is_the_logout_form_in_settings(client):
    main = _account(client)
    settings = _section(main, "ax-settings")
    form = re.search(r'<form method="post" action="/logout"[^>]*>.*?</form>', settings, flags=re.S)
    assert form, "the /logout form is in Settings"
    assert re.search(r'<input type="hidden" name="csrf_token" value="[^"]+">', form.group(0))
    assert re.search(r"<button [^>]*type=\"submit\"[^>]*>\s*Sign out\s*</button>", form.group(0))
    assert main.count('action="/logout"') == 1


def test_the_recovery_email_sits_in_settings_before_sign_out(engine):
    client = _mail_on(worlds.client_of(worlds.TRADER, engine))
    main = _account(client)
    settings = _section(main, "ax-settings")
    assert 'id="password-reset"' in settings  # the link "Add a recovery email first" lands here
    assert 'action="/account/recovery-email"' in settings
    assert settings.index('id="password-reset"') < settings.index('action="/logout"')
    assert main.count('id="password-reset"') == 1
    assert main.count("Password reset") == 1


def test_without_mail_settings_has_no_recovery_email(client):
    settings = _section(_account(client), "ax-settings")
    assert 'id="password-reset"' not in settings


# ---------- gate 4: the words say what /budget shows ----------


def _budget_read(client, against: str) -> str:
    answer = client.get(f"/budget/against?against={against}", headers={"HX-Request": "true"})
    assert answer.status_code == 200
    return _text(answer.text)


def test_not_set_describes_the_try_a_number_read(engine):
    """It shows how many lost more than the number, and what the part past it came to."""
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    assert "Try a number against your own losses" in client.get("/budget").text
    read = _budget_read(client, "1")
    assert re.search(r"\d+ of your \d+ same-day \w+ lost more than ", read), read
    assert "The part past " in read
    assert "lost more than it" in NOT_SET and "what the part past it came to" in NOT_SET
    assert _setting(_account(client))[2] == NOT_SET


def test_set_describes_the_count_past_his_number(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _declare(client, "1")
    budget = _text(_main(client.get("/budget").text))
    assert re.search(r"\d+ \w+ lost more than your number\.", budget), budget
    assert _setting(_account(client))[2].endswith("lost more than that")
