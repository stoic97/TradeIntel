"""TICKET-1333: one Connect-tab frame for Dhan, Zerodha, Upstox and Groww.

Gate 1: one template and one registry entry per broker, with no per-broker copy of the layout;
Dhan's page on main renders through it. Gate 2: each broker's frame shows its fields, its boxed
values with Copy, the redirect box only for a broker that signs in on its own page, the button
waiting until every box is filled, and its expiry footnote. Gate 3: at phone width the steps
sit under the card. Gate 4: every new sentence is D9-signed on the ticket (request in comment
18761, signed by rikk in 18762); they are typed below from that request, not read back from
connect_guides.py.

The app's name and description in every broker's form are the founder's ruling on the epic
(comment 18758, item 2): "PlusEV Scope" and "Trade review with PlusEV Scope", postback empty.
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.api import brokers
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import connect_frame as cf

TEMPLATES = Path("services/production/api/templates")
CSS = Path("services/production/api/static/css/pages/connect-broker.css")
JS = Path("services/production/api/static/js")

APP_NAME = "PlusEV Scope"  # ruling 18758, item 2
DESCRIPTION = "Trade review with PlusEV Scope"  # ruling 18758, item 2
OAUTH = ("zerodha", "upstox")
TOKEN = ("dhan", "groww")

# ---------- the words, typed from the D9 request on the ticket (18761, signed in 18762) ----------

READ_ONLY = "Scope only reads your trades. It never places, changes or cancels an order."
HINT_EMPTY = "Fill in the details above first. The steps show where to find each one."
HINT_READY = {
    # Changed for the founder's ruling of 20 Dec on the epic (18773): once filled, the hint says
    # what happens next; D9 request 18774, signed in 18775.
    "zerodha": "You sign in on Zerodha's own page next. Scope never sees your password.",
    "upstox": "You sign in on Upstox's own page next. Scope never sees your password.",
    "dhan": "Scope checks this token with Dhan, then links your account, read-only.",
    "groww": "Scope checks this token with Groww, then links your account, read-only.",
}
BUTTON = {
    "zerodha": "Continue to Zerodha",
    "upstox": "Continue to Upstox",
    "dhan": "Connect Dhan",
    "groww": "Connect Groww",
}
INTRO = {
    "zerodha": "Make your own free app on the Kite developer console and paste its details "
    "here, then sign in on Zerodha's own page.",
    "upstox": "Make your own free app on Upstox developer apps and paste its details here, then "
    "sign in on Upstox's own page.",
    "dhan": "Make a token on Dhan's API page and paste it here with your Client ID. Scope reads "
    "your trades with it and nothing else.",
    "groww": "Make a token on Groww's API keys page and paste it here with your Groww account ID.",
}
LINK = {
    "zerodha": ("Kite developer console", "https://developers.kite.trade/apps"),
    "upstox": ("Upstox developer apps", "https://account.upstox.com/developer/apps"),
    "dhan": ("Dhan's API page", "https://web.dhan.co/index/profile"),
    "groww": ("Groww's API keys page", "https://groww.in/trade-api/api-keys"),
}
OPEN = {
    "zerodha": "Open Kite developer console",
    "upstox": "Open Upstox developer apps",
    "dhan": "Open Dhan",
    "groww": "Open Groww",
}
REDIRECT = {
    "zerodha": (
        "Redirect URL for your Zerodha app",
        "http://testserver/connect/zerodha/callback",
        "Paste it into your app exactly as it is. Zerodha refuses the sign-in if even one "
        "character differs, a slash at the end included.",
    ),
    "upstox": (
        "Redirect URL for your Upstox app",
        "http://testserver/connect/upstox/callback",
        "Paste it into your app exactly as it is. Upstox refuses the sign-in if even one "
        "character differs, a slash at the end included.",
    ),
}
EXPIRY = {
    "zerodha": "Zerodha ends this access each morning around 6am, so you sign in on Zerodha "
    "again each day you trade.",
    "upstox": "Upstox ends this access each night around 3:30am, so you sign in on Upstox again "
    "each day you trade.",
    # Changed by hand for TICKET-1457: the 24 hours, when he is asked again, and that
    # connecting again is the last three steps (D9 on that ticket).
    "dhan": "Dhan's token lasts 24 hours. When it ends, Scope asks you to connect again the next "
    "time you open it: steps 3 to 5 once more, since the free plan stays on.",
    "groww": "When your Groww token ends, you make a fresh one and paste it here.",
}
# (name, label, placeholder, helper, secret)
FIELDS = {
    "zerodha": (
        ("api_key", "API key", "Your Kite Connect app's API key", "", False),
        ("api_secret", "API secret", "Your app's API secret", "", True),
        (
            "client_id",
            "Zerodha client ID",
            "Like AB1234, on your Kite profile",
            "Scope checks it against the account you sign in with, so a different Zerodha "
            "account can't be linked by mistake.",
            False,
        ),
    ),
    "upstox": (
        ("api_key", "API key", "Your Upstox app's API key", "", False),
        ("api_secret", "API secret", "Your app's API secret", "", True),
        (
            "user_id",
            "Upstox user ID (UCC)",
            "On your Upstox profile",
            "Scope checks it against the account you sign in with, so a different Upstox "
            "account can't be linked by mistake.",
            False,
        ),
    ),
    "dhan": (
        # Changed by hand for TICKET-1457: the Client ID is digits, not the UCC (rikk's review).
        ("client_id", "Dhan Client ID", "Digits only, not your UCC", "", False),
        ("token", "Access token", "The token Dhan made for you", "", True),
    ),
    "groww": (
        (
            "client_id",
            "Groww account ID",
            "Your Groww account ID",
            "On Groww, under Profile, then Trading preferences.",
            False,
        ),
        ("token", "Access token", "The token Groww made for you", "", True),
    ),
}
# Each step: (title, body, ((label, value, has Copy), ...))
STEPS = {
    "zerodha": (
        (
            "Sign in to the Kite developer console",
            "Use the button above. The console is a separate account from your Kite login: sign "
            "up with the email on your Zerodha account, or log in if you already have one.",
            (),
        ),
        (
            "Create a free Personal app",
            "On My Apps, tap Create new app and choose Kite Connect Personal. It's free; you "
            "don't need the paid plan.",
            (),
        ),
        (
            "Fill in the form",
            "Copy each value into the matching box. Paste the redirect URL exactly: Kite refuses "
            "even one extra slash.",
            (
                ("App name", APP_NAME, True),
                ("Zerodha client ID", "Yours, from your Kite profile", False),
                ("Redirect URL", "http://testserver/connect/zerodha/callback", True),
                ("Postback URL", "Leave empty", False),
                ("Description", DESCRIPTION, True),
            ),
        ),
        (
            "Copy your API key and secret",
            "Accept the terms, tap Create and open the app. Copy the API key, then tap Show API "
            "secret and copy that too. If the secret isn't there yet, wait a minute and reload.",
            (),
        ),
        (
            "Continue to Zerodha",
            "Paste the key, the secret and your client ID here, tap Continue to Zerodha and sign "
            "in with your password and 2FA. Zerodha then sends you back to Scope.",
            (),
        ),
    ),
    "upstox": (
        (
            "Sign in to Upstox developer apps",
            "Use the button above and log in with your usual Upstox account. Developer apps are "
            "free; there is no plan to choose.",
            (),
        ),
        ("Create a new app", "Tap Create New App.", ()),
        (
            "Fill in the form",
            "Copy each value into the matching box. Paste the redirect URL exactly: Upstox "
            "refuses even one extra slash.",
            (
                ("App name", APP_NAME, True),
                ("Redirect URL", "http://testserver/connect/upstox/callback", True),
                ("Postback URL", "Leave empty", False),
                ("Description", DESCRIPTION, True),
            ),
        ),
        (
            "Copy your API key and secret",
            "Accept the terms, tap Done and open the app. Copy the API key, then reveal the API "
            "secret and copy it.",
            (),
        ),
        (
            "Continue to Upstox",
            "Paste the key and the secret here with your Upstox user ID (UCC, on your Upstox "
            "profile). Tap Continue to Upstox and sign in. Upstox then sends you back to Scope.",
            (),
        ),
    ),
    # Changed by hand for TICKET-1457: Dhan's screens one step each, revised on rikk's review
    # against his own Dhan account (25 Dec 2026); D9 on that ticket.
    "dhan": (
        (
            "Open DhanHQ Trading APIs",
            "The button opens your Dhan profile (log in to Dhan Web if asked). In the left menu, "
            "under Manage Account, tap DhanHQ Trading APIs. No developer sign-up is needed.",
            (),
        ),
        (
            "Subscribe to the free plan",
            "On the Trading & Data APIs tab, find Free Tier: Trading APIs (₹0) and tap Subscribe "
            "Plan for FREE. Scope uses only its Past Trades, which reads your trades and places "
            "none. Generate Access Token works once the free plan is on.",
            (),
        ),
        (
            "Check the switch says Access Token",
            "Open the Generate Access Token / API Key tab. Check the switch at the top right says "
            "Access Token, not API Key. If you see a Redirect URL box, you're on API Key: tap the "
            "switch over to Access Token.",
            (),
        ),
        (
            "Fill in Dhan's form",
            "Fill in Dhan's boxes as below, then tap Generate Access Token. Dhan's note under the "
            "form is its standard wording for any token. Scope only reads your trades and never "
            "places an order.",
            (
                ("Application Name", APP_NAME, True),
                ("Token validity", "24 Hours", False),
                ("Postback URL (Optional)", "Leave empty", False),
            ),
        ),
        (
            "Copy the token and your Client ID",
            "Copy the token as soon as Dhan shows it. Your Client ID is digits only, the number "
            "in Dhan's TRADE_HISTORY file names. It is not the UCC (letters and digits) shown in "
            "your Global Transactions file. Paste both here and tap Connect Dhan.",
            (),
        ),
    ),
    "groww": (
        (
            "Open Groww's API keys page",
            "Use the button above and log in. If Groww asks you to turn on the Trade API first, "
            "accept it and come back to API keys.",
            (),
        ),
        (
            "Generate an access token",
            "Tap Generate access token, name it as below, and copy the token.",
            (("Token name", APP_NAME, True),),
        ),
        (
            "Find your account ID and connect",
            "Your Groww account ID is under Profile, then Trading preferences. Paste it here "
            "with the token, then tap Connect Groww.",
            (),
        ),
    ),
}
NAME = {"zerodha": "Zerodha", "upstox": "Upstox", "dhan": "Dhan", "groww": "Groww"}
COUNT_WORDS = {3: "3 steps · about two minutes", 5: "5 steps · about two minutes"}


def _steps_of(html: str) -> list[str]:
    ol = re.search(r'<ol class="guide__steps[^"]*"[^>]*>(.*?)</ol>', html, re.DOTALL)
    assert ol, "the panel has numbered steps"
    return re.findall(r"<li\b[^>]*>(.*?)</li>", ol.group(1), re.DOTALL)


# ---------- gate 1: one template, one entry per broker ----------


def test_the_registry_has_an_entry_for_each_broker_that_connects():
    """The four signed here are in it; it is not limited to them (Fyers joins by 1342)."""
    keys = cf.registry_keys()
    assert set(cf.BROKERS) <= set(keys)
    assert len(keys) == len(set(keys)), "one entry per broker"


def test_every_entry_is_a_registry_broker_with_a_shape_the_frame_draws():
    """Whatever the count: a broker he signs in on has its own callback path, a token broker
    has none, and each links to its broker's page where the app or token is made."""
    guides = cf.connect_guides
    assert guides is not None
    for key, g in guides.BY_BROKER.items():
        assert key in brokers.BY_KEY, key
        assert brokers.BY_KEY[key].connect_url, key
        assert g.how in (guides.OAUTH, guides.TOKEN), key
        if g.how == guides.OAUTH:
            assert g.redirect_path == f"/connect/{key}/callback", key
        else:
            assert g.redirect_path == "", key
        assert g.fields and g.steps and g.expiry, key
        html = cf.render_frame(key)
        assert ("connect-frame__redirect" in html) is (g.how == guides.OAUTH), key
        assert cf.said(cf.submit_button(html)) in (f"Continue to {g.name}", f"Connect {g.name}")


def test_there_is_no_per_broker_connect_template():
    """The frame is one file; Dhan's own one-column page is gone, and no broker has its own.

    Changed by hand for 1351 (gate 8, comment 18852): the carve-out for the four pages still to
    move onto the frame is gone, now that they render through it."""
    assert (TEMPLATES / "connect" / "_frame.html").is_file()
    assert (TEMPLATES / "connect" / "broker.html").is_file()
    for key in cf.registry_keys():
        assert not (TEMPLATES / "connect" / f"{key}.html").exists(), key


def test_dhans_page_renders_through_the_frame(client):
    html = cf.main_of(client.get("/connect/dhan").text)
    assert 'class="connect-frame"' in html
    assert 'class="card card--white connect-frame__card"' in html
    assert '<aside class="guide connect-frame__panel"' in html
    text = cf.said(html)
    assert "How to connect Dhan" in text
    assert INTRO["dhan"] in text


# ---------- gate 2: each broker's fields, boxed values, redirect box, button, footnote ----------


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_broker_shows_its_fields_with_password_managers_off(key):
    html = cf.render_frame(key)
    got = cf.inputs(html)
    assert list(got) == [f[0] for f in FIELDS[key]]
    text = cf.said(html)
    for name, label, placeholder, helper, secret in FIELDS[key]:
        tag = got[name]
        assert label in text, label
        assert f'placeholder="{placeholder}"'.replace("'", "&#39;") in tag, (name, tag)
        if helper:
            assert helper in text, helper
        for off in ("data-1p-ignore", 'data-lpignore="true"', 'data-form-type="other"'):
            assert off in tag, (name, off)
        if secret:
            assert 'type="password"' in tag and 'autocomplete="new-password"' in tag
        else:
            assert 'type="text"' in tag and 'autocomplete="off"' in tag
        assert " required" in tag


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_broker_shows_its_steps_with_titles_and_boxed_values(key):
    html = cf.render_frame(key)
    steps = _steps_of(html)
    assert len(steps) == len(STEPS[key])
    for raw, (title, body, boxed) in zip(steps, STEPS[key], strict=True):
        li = unescape(raw)
        assert re.search(r"<strong\b[^>]*>" + re.escape(title) + "</strong>", li), title
        assert body in li, body
        rows = re.findall(r'<div class="connect-boxed__row">(.*?)</div>', li, re.DOTALL)
        assert len(rows) == len(boxed)
        for row, (label, value, has_copy) in zip(rows, boxed, strict=True):
            assert cf.said(row).startswith(f"{label} {value}"), row
            assert ("data-copy=" in row) is has_copy, (label, row)
    meta = COUNT_WORDS[len(STEPS[key])]
    assert meta in cf.said(html)


@pytest.mark.parametrize("key", cf.BROKERS)
def test_the_app_name_is_plusev_scope_with_a_copy_button(key):
    buttons = cf.copy_buttons(cf.render_frame(key))
    assert APP_NAME in buttons
    tag = buttons[APP_NAME]
    assert " hidden" in tag, "without a script the value is text he selects"
    assert 'type="button"' in tag


@pytest.mark.parametrize("key", cf.BROKERS)
def test_every_copy_button_says_copy_then_copied(key):
    """Found in the page read: the button printed a method's name, not "Copy"."""
    html = cf.render_frame(key)
    tags = re.findall(r"<button\b[^>]*\bdata-copy=[^>]*>(.*?)</button>", html, re.DOTALL)
    assert tags and all(cf.said(t) == "Copy" for t in tags), tags
    for value, tag in cf.copy_buttons(html).items():
        assert 'data-copied="Copied"' in tag, value
        assert re.search(r'aria-label="Copy [^"]+"', tag), value


@pytest.mark.parametrize("key", OAUTH)
def test_a_broker_he_signs_in_on_has_the_redirect_box_with_copy(key):
    html = cf.render_frame(key)
    label, url, help_line = REDIRECT[key]
    text = cf.said(html)
    assert label in text and help_line in text
    redirect = re.search(r'<div class="connect-frame__redirect">(.*?)</div>', html, re.DOTALL)
    assert redirect and url in cf.said(redirect.group(1))
    assert url in cf.copy_buttons(html)
    assert DESCRIPTION in cf.copy_buttons(html)


@pytest.mark.parametrize("key", TOKEN)
def test_a_token_broker_has_no_redirect_box(key):
    html = cf.render_frame(key)
    assert "connect-frame__redirect" not in html
    # Changed by hand for TICKET-1457: Dhan's steps name a Redirect URL only to say it means
    # the wrong switch; no token broker has a redirect box or label of its own.
    assert "Redirect URL for your" not in cf.said(html)
    assert "/callback" not in html


@pytest.mark.parametrize("key", cf.BROKERS)
def test_the_button_waits_for_every_box_and_says_why(key):
    html = cf.render_frame(key)
    button = cf.submit_button(html)
    assert cf.said(button) == BUTTON[key]
    assert " disabled" not in button, "without a script the button is live"
    assert re.search(r"<form\b[^>]*data-ready-form", html)
    hint = re.search(r"<p\b[^>]*data-ready-hint[^>]*>(.*?)</p>", html, re.DOTALL)
    assert hint, "a hint sits under the button"
    assert cf.said(hint.group(1)) == HINT_EMPTY
    assert f'data-empty="{HINT_EMPTY}"' in hint.group(0)
    assert f'data-ready="{HINT_READY[key]}"'.replace("'", "&#39;") in hint.group(0)


def test_the_hint_never_asks_for_a_tick():
    """Ruling 18773: pressing Connect is his agreement, so there is no tick to ask for."""
    for key in cf.registry_keys():
        assert cf.frame(key)["hint_empty"] == HINT_EMPTY, key
        assert "tick" not in cf.said(cf.render_frame(key)), key


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_broker_shows_its_heading_intro_link_and_expiry(key):
    html = cf.render_frame(key)
    text = cf.said(html)
    name = NAME[key]
    assert f"Connect {name}" in text and READ_ONLY in text
    assert INTRO[key] in text
    assert f"How to connect {name}" in text
    link_words, url = LINK[key]
    links = re.findall(r'<a\b[^>]*href="' + re.escape(url) + r'"[^>]*>(.*?)</a>', html)
    # The intro's link, the panel's Open button, and the blocked-window line's plain link.
    # Changed by hand for TICKET-1339: the docked guide repeats the Open button in its header,
    # and the blocked-window line moved into the guide, which is what opens the broker's tab.
    assert [cf.said(w) for w in links] == [link_words, OPEN[key], OPEN[key], "Open it here"]
    assert html.count('target="_blank" rel="noopener noreferrer"') >= 2
    expiry = re.search(r'<p class="[^"]*connect-frame__expiry[^"]*">(.*?)</p>', html, re.DOTALL)
    assert expiry and cf.said(expiry.group(1)) == EXPIRY[key]


def test_the_page_loads_the_copy_and_ready_scripts(client):
    html = client.get("/connect/dhan").text
    for name in ("copy.js", "form-ready.js"):
        assert re.search(r'<script src="/static/js/' + re.escape(name) + r"\?v=", html), name
        served = client.get(f"/static/js/{name}")
        assert served.status_code == 200
    copy = (JS / "copy.js").read_text(encoding="utf-8")
    assert "navigator.clipboard" in copy and "data-copied" in copy
    ready = (JS / "form-ready.js").read_text(encoding="utf-8")
    assert "[required]" in ready and ".disabled" in ready and "data-ready-hint" in ready


# ---------- gate 3: phone width ----------


def test_the_frame_is_one_column_until_the_screen_holds_two():
    css = CSS.read_text(encoding="utf-8")
    outside = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^}]*\})*[^}]*\}", "", css)
    base = re.search(r"\.connect-frame \{([^}]*)\}", outside)
    assert base and "display: grid" in base.group(1)
    assert "grid-template-columns" not in base.group(1), "a phone gets one column"
    wide = re.search(r"@media \(min-width: 900px\) \{ \.connect-frame \{([^}]*)\}", css)
    assert wide and "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr)" in wide.group(1)
    # A long redirect URL breaks rather than pushing a phone sideways.
    value = re.search(r"\.copy-row__value \{([^}]*)\}", css)
    assert value and "overflow-wrap: anywhere" in value.group(1)


def test_the_panel_comes_after_the_card_in_the_page():
    """Stacked on a phone, the steps sit under the card: the order of the page is the order."""
    html = cf.render_frame("zerodha")
    assert html.index("connect-frame__card") < html.index("connect-frame__panel")


# ---------- negative space ----------


@pytest.mark.parametrize("key", cf.BROKERS)
def test_a_frame_says_nothing_of_another_broker(key):
    text = cf.said(cf.render_frame(key))
    for other in cf.registry_keys():
        if other != key:
            assert brokers.BY_KEY[other].name not in text, (key, other)


def test_dhans_page_keeps_no_old_one_column_steps(client):
    text = cf.said(cf.main_of(client.get("/connect/dhan").text))
    assert "Make a token on Dhan · 3 steps, about two minutes" not in text
    assert "Application name: Scope." not in text


# ---------- page read of #481 (rikk's session, 19 Dec): titles, the folded consent, Guide me ----------

CONSENT_SUMMARY = "Before you connect: what Scope keeps, for how long, and how to stop"
"""The founder's ruling on the ticket; D9 request 18766, signed in 18767."""
CSS_DIR = Path("services/production/api/static/css/pages")


@pytest.mark.parametrize("key", cf.BROKERS)
def test_a_steps_title_and_body_are_separate_elements(key):
    """The title read into its body as one sentence; now it is a line of its own."""
    for raw, (title, body, _boxed) in zip(_steps_of(cf.render_frame(key)), STEPS[key], strict=True):
        li = unescape(raw)
        assert re.search(
            r'<strong class="connect-steps__title">' + re.escape(title) + r"</strong>\s*"
            r'<p class="connect-steps__body">' + re.escape(body) + "</p>",
            li,
        ), title
    css = CSS.read_text(encoding="utf-8")
    title_rule = re.search(r"\.connect-steps__title \{([^}]*)\}", css)
    assert title_rule and "display: block" in title_rule.group(1)
    body_rule = re.search(r"\.connect-steps__body \{([^}]*)\}", css)
    assert body_rule and "font-weight: 400" in body_rule.group(1)


def _form_of(html: str) -> str:
    found = re.search(r'<form class="connect-frame__form".*?</form>', html, re.DOTALL)
    assert found, "the card has its form"
    return found.group(0)


AGREEMENT = {
    # Ruling 18773 on the epic; D9 request 18774, signed in 18775.
    "zerodha": "Pressing Continue to Zerodha is your agreement: Scope reads your Zerodha trades, "
    "read-only, and never places, changes or cancels an order. Your app's key and secret and each "
    "day's key are kept encrypted and used only to read your trades. You can disconnect at any "
    "time.",
    "upstox": "Pressing Continue to Upstox is your agreement: Scope reads your Upstox trades, "
    "read-only, and never places, changes or cancels an order. Your app's key and secret and each "
    "day's key are kept encrypted and used only to read your trades. You can disconnect at any "
    "time.",
    "dhan": "Pressing Connect Dhan is your agreement: Scope reads your Dhan trades, read-only, and "
    "never places, changes or cancels an order. Your token is kept encrypted and used only to "
    "read your trades. You can disconnect at any time.",
    "groww": "Pressing Connect Groww is your agreement: Scope reads your Groww trades, read-only, "
    "and never places, changes or cancels an order. Your token is kept encrypted and used only "
    "to read your trades. You can disconnect at any time.",
}


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_broker_states_what_pressing_its_button_agrees_to(key):
    assert cf.frame(key)["agreement"] == AGREEMENT[key]


def _consent_part_of(form: str) -> tuple[re.Match, str]:
    fold = re.search(r'<details class="connect-broker__consent">(.*?)</details>', form, re.DOTALL)
    assert fold, "the consent text is in a fold he opens"
    return fold, form.split("</details>", 1)[1]


def test_the_consent_text_is_folded_and_the_statement_sits_above_the_button(client):
    form = _form_of(client.get("/connect/dhan").text)
    fold, after_fold = _consent_part_of(form)
    assert " open" not in fold.group(0).split(">", 1)[0], "folded until he opens it"
    summary = re.search(r"<summary\b[^>]*>(.*?)</summary>", fold.group(1), re.DOTALL)
    assert summary and cf.said(summary.group(1)) == CONSENT_SUMMARY
    # Changed by hand on merging 1337: "your settings" is a link to his accounts list, so the
    # full stop after it follows a tag; the words read the same.
    inside = re.sub(r" ([.,])", r"\1", cf.said(fold.group(1)))
    for words in (
        cs.BROKER_PULL.what_we_fetch,
        cs.BROKER_PULL.promise,
        cs.BROKER_PULL.how_to_stop,
        cs.BROKER_PULL.what_stopping_keeps,
    ):
        assert words in inside, "the full text is unchanged and reachable"
    statement = re.search(
        r'<p class="body-small connect-broker__agreement">(.*?)</p>(.*?)<button',
        after_fold,
        re.DOTALL,
    )
    assert statement, "the statement comes after the fold and before the button"
    assert cf.said(statement.group(1)) == AGREEMENT["dhan"]
    assert statement.group(2).strip() == "", "the statement sits directly above the button"


def test_there_is_no_tick_box(client):
    """Ruling 18773: pressing Connect is the consent; the form has no checkbox at all."""
    html = client.get("/connect/dhan").text
    assert 'type="checkbox"' not in _form_of(html)
    assert 'name="agree"' not in html


def test_once_agreed_the_fold_and_statement_stay_and_there_is_still_no_tick(client, engine):
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).first()
        bc.grant(sess, trader)
        sess.commit()
    form = _form_of(client.get("/connect/dhan").text)
    _consent_part_of(form)
    assert AGREEMENT["dhan"] in cf.said(form)
    assert 'type="checkbox"' not in form


def test_guide_me_stays_hidden_while_its_hidden_attribute_is_set(client):
    """At phone width, and with no script, "Guide me" showed on the frame: the kit's .btn sets a
    display, which beats the hidden attribute. The frame's own stylesheet hides it.

    Changed by hand for TICKET-1339: the frame's button is now the docked guide's, shown by its
    script at every width (a phone gets the guide as a full-width sheet), and the rule covers
    every hidden element in the frame, the guide's own buttons included."""
    css = CSS.read_text(encoding="utf-8")
    rule = re.search(r"\.connect-frame \[hidden\] \{([^}]*)\}", css)
    assert rule and "display: none" in rule.group(1)
    html = cf.main_of(client.get("/connect/dhan").text)
    frame = html.split('class="connect-frame"', 1)[1]
    button = re.search(r"<button\b[^>]*data-guide-open[^>]*>", frame)
    assert button, "the guide's button sits inside the frame, where the rule reaches it"
    assert " hidden" in button.group(0), "hidden until the script shows it"
