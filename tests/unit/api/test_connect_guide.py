"""TICKET-1339: the docked connect guide, step by step, each value asked where he gets it.

Gate 1: per broker, the guide's steps; each field at the step where he gets its value, mirrored
from the main form; Copy and Paste buttons with their labels; the last step's button disabled
until the form is filled. Gate 2 (Safari, Chrome, phone) is the page read: a headless browser
walks the guide on the local app, and the phone width makes it a full-width sheet (pinned here
in the stylesheet). Gate 3: every new sentence is D9-requested on the ticket; the words below
are typed from that request, not read back from connect_guides.py.

Which field sits at which step, and what ticks a step, are typed from the broker's own steps
(the ticket: "each value is asked for at the step he gets it"; "a step's tick comes from what
he did: opened the broker page, copied the redirect URL, filled the step's fields").

Without a script the guide is not offered: it is drawn hidden, its button is hidden, and its
boxes carry no form name, so the main form and the right panel work alone (the ticket).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.helpers import connect_frame as cf

JS = Path("services/production/api/static/js/connect-guide.js")
CSS = Path("services/production/api/static/css/pages/connect-broker.css")

# ---------- the words, typed from the D9 request on the ticket ----------

GUIDE_ME = "Guide me, step by step"
GUIDE_SHOWN = "Guide showing"
STEP_OF = "Step {k} of {n}"
BACK = "Back"
NEXT = "Next step"
CLOSE = "Close guide"
CLOSE_LABEL = "Close the guide"
PASTE = "Paste"
PASTE_BLOCKED = (
    "Your browser kept Scope from reading what you copied. Tap the box and paste it yourself: "
    "Ctrl+V, or ⌘V on a Mac."
)
NOTE = (
    "{name} opens in a new tab. This guide stays here: switch back to this tab whenever you have "
    "a value to paste."
)
DONE = "Done"
# Signed earlier, reused (1306: comment 18617, signed in 18618).
BLOCKED = "Your browser kept {name} from opening."
OPEN_IT_HERE = "Open it here"

NAME = {"zerodha": "Zerodha", "upstox": "Upstox", "dhan": "Dhan", "groww": "Groww"}
URL = {
    "zerodha": "https://developers.kite.trade/apps",
    "upstox": "https://account.upstox.com/developer/apps",
    "dhan": "https://web.dhan.co/index/profile",
    "groww": "https://groww.in/trade-api/api-keys",
}
REDIRECT = {
    "zerodha": "http://testserver/connect/zerodha/callback",
    "upstox": "http://testserver/connect/upstox/callback",
    "dhan": "",
    "groww": "",
}
BUTTON = {
    "zerodha": "Continue to Zerodha",
    "upstox": "Continue to Upstox",
    "dhan": "Connect Dhan",
    "groww": "Connect Groww",
}
# The fields asked at each step, in order (the main form's names).
ASKS = {
    "zerodha": ((), (), ("client_id",), ("api_key", "api_secret"), ()),
    "upstox": ((), (), (), ("api_key", "api_secret"), ("user_id",)),
    # Changed by hand for TICKET-1457: Dhan's four screens, walked live on 25 Dec 2026.
    "dhan": ((), (), (), ("token", "client_id")),
    "groww": ((), ("token",), ("client_id",)),
}
# What ticks each step on its own: the broker page opened, the redirect URL copied, or nothing
# but the step's fields ("").
DONE_WHEN = {
    "zerodha": ("opened", "", "redirect", "", ""),
    "upstox": ("opened", "", "redirect", "", ""),
    "dhan": ("opened", "", "", ""),  # changed by hand for TICKET-1457: four steps
    "groww": ("opened", "", ""),
}
# The values he copies into the broker's form, by step (from the signed steps of 1333).
COPIES = {
    "zerodha": (
        (),
        (),
        (
            "PlusEV Scope",
            "http://testserver/connect/zerodha/callback",
            "Trade review with PlusEV Scope",
        ),
        (),
        (),
    ),
    "upstox": (
        (),
        (),
        (
            "PlusEV Scope",
            "http://testserver/connect/upstox/callback",
            "Trade review with PlusEV Scope",
        ),
        (),
        (),
    ),
    "dhan": ((), (), ("PlusEV Scope",), ()),  # changed by hand for TICKET-1457: four steps
    "groww": ((), ("PlusEV Scope",), ()),
}
LABEL = {
    ("zerodha", "api_key"): "API key",
    ("zerodha", "api_secret"): "API secret",
    ("zerodha", "client_id"): "Zerodha client ID",
    ("upstox", "api_key"): "API key",
    ("upstox", "api_secret"): "API secret",
    ("upstox", "user_id"): "Upstox user ID (UCC)",
    ("dhan", "client_id"): "Dhan Client ID",
    ("dhan", "token"): "Access token",
    ("groww", "client_id"): "Groww account ID",
    ("groww", "token"): "Access token",
}
SECRET = {"api_secret", "token"}


def _guide_inputs(inside: str) -> list[str]:
    return re.findall(r"<input\b[^>]*\bdata-mirror=[^>]*>", inside)


# ---------- the registry: each value asked once, each tick from a signal ----------


def test_every_field_is_asked_at_exactly_one_step():
    """Any broker entry, however many there are: the guide asks for every field of the form,
    once, so the guide and the form never disagree on what is needed."""
    guides = cf.connect_guides
    assert guides is not None
    for key, g in guides.BY_BROKER.items():
        asked = [name for s in g.steps for name in s.asks]
        assert sorted(asked) == sorted(f.name for f in g.fields), key
        for s in g.steps:
            assert s.done_when in ("", guides.OPENED, guides.REDIRECT_COPIED), (key, s.title)
            if s.done_when == guides.REDIRECT_COPIED:
                assert g.redirect_path, f"{key}: only a broker with a redirect URL copies one"


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_step_carries_its_fields_and_its_tick_signal(key):
    steps = cf.dock_steps(cf.render_frame(key))
    assert len(steps) == len(ASKS[key])
    for i, (tag, inside) in enumerate(steps):
        assert (cf.attr(tag, "data-asks") or "").split() == list(ASKS[key][i]), (key, i)
        assert (cf.attr(tag, "data-done-when") or "") == DONE_WHEN[key][i], (key, i)
        mirrored = [cf.attr(t, "data-mirror") for t in _guide_inputs(inside)]
        assert mirrored == list(ASKS[key][i]), (key, i)


@pytest.mark.parametrize("key", cf.BROKERS)
def test_the_guide_knows_the_broker_page_and_the_redirect_url(key):
    tag = cf.open_tag(cf.dock(cf.render_frame(key)))
    assert cf.attr(tag, "data-url") == URL[key]
    assert cf.attr(tag, "data-redirect") == REDIRECT[key]
    assert cf.attr(tag, "data-step-of") == STEP_OF
    assert cf.attr(tag, "data-broker") == key


# ---------- the guide's fields mirror the main form's ----------


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_guide_field_mirrors_a_main_form_field_and_has_paste(key):
    html = cf.render_frame(key)
    main = cf.inputs(html)
    for _tag, inside in cf.dock_steps(html):
        for box in _guide_inputs(inside):
            name = cf.attr(box, "data-mirror")
            assert name in main, f"{key}: the guide's {name} mirrors the form's own box"
            assert cf.attr(box, "name") is None, "only the main form's box is sent"
            assert cf.attr(box, "id") == f"guide-field-{name}"
            assert cf.attr(box, "type") == ("password" if name in SECRET else "text")
            if name in SECRET:
                assert cf.attr(box, "autocomplete") == "new-password"
            for off in ("data-1p-ignore", "data-lpignore", "data-form-type"):
                assert cf.attr(box, off) is not None, (key, name, off)
            label = LABEL[(key, name)]
            assert re.search(
                r'<label\b[^>]*for="guide-field-'
                + name
                + r'"[^>]*>'
                + re.escape(label)
                + "</label>",
                inside,
            ), (key, name)
            paste = re.search(
                r'<button\b[^>]*data-paste="' + name + r'"[^>]*>(.*?)</button>', inside, re.DOTALL
            )
            assert paste, (key, name)
            assert cf.said(paste.group(1)) == PASTE
            assert cf.attr(paste.group(0), "aria-label") == f"{PASTE} {label}"
            assert cf.attr(paste.group(0), "type") == "button"
            blocked = re.search(
                r'<p\b[^>]*data-paste-blocked="' + name + r'"[^>]*>(.*?)</p>', inside, re.DOTALL
            )
            assert blocked and cf.attr(cf.open_tag(blocked.group(0)), "hidden") is not None
            assert cf.said(blocked.group(1)) == PASTE_BLOCKED


def test_the_guide_sits_outside_the_main_form():
    """A guide box is never sent: the form posts its own boxes, which the guide mirrors."""
    for key in cf.registry_keys():
        html = cf.render_frame(key)
        form = re.search(r"<form\b.*?</form>", html, re.DOTALL)
        assert form and "data-connect-guide" not in form.group(0), key


# ---------- Copy on every value he types into the broker's form ----------


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_step_has_copy_on_the_values_for_the_brokers_form(key):
    for i, (_tag, inside) in enumerate(cf.dock_steps(cf.render_frame(key))):
        buttons = re.findall(
            r'<button\b[^>]*\bdata-copy="[^"]*"[^>]*>.*?</button>', inside, re.DOTALL
        )
        assert [cf.attr(b, "data-copy") for b in buttons] == list(COPIES[key][i]), (key, i)
        for b in buttons:
            assert cf.said(b) == "Copy" and cf.attr(b, "data-copied") == "Copied"
            assert (cf.attr(b, "aria-label") or "").startswith("Copy ")


# ---------- the shell: count, progress, close, back and next, the last step's button ----------


@pytest.mark.parametrize("key", cf.BROKERS)
def test_the_guide_has_its_count_progress_close_and_buttons(key):
    html = cf.render_frame(key)
    dock = cf.dock(html)
    assert cf.attr(cf.open_tag(dock), "hidden") is not None, "without a script it is not there"
    assert re.search(r"<[^>]*data-guide-count[^>]*>\s*</", dock), "the script writes Step k of N"
    assert re.search(r"<[^>]*data-guide-bar[^>]*>", dock)
    close = re.search(r"<button\b[^>]*data-guide-close[^>]*>(.*?)</button>", dock, re.DOTALL)
    assert close and cf.said(close.group(1)) == CLOSE
    assert cf.attr(close.group(0), "aria-label") == CLOSE_LABEL
    back = re.search(r"<button\b[^>]*data-guide-back[^>]*>(.*?)</button>", dock, re.DOTALL)
    assert back and cf.said(back.group(1)) == BACK
    nxt = re.search(r"<button\b[^>]*data-guide-next[^>]*>(.*?)</button>", dock, re.DOTALL)
    assert nxt and cf.said(nxt.group(1)) == NEXT
    final = re.search(r"<button\b[^>]*data-guide-connect[^>]*>(.*?)</button>", dock, re.DOTALL)
    assert final and cf.said(final.group(1)) == BUTTON[key]
    assert cf.attr(final.group(0), "disabled") is not None, "disabled until the form is filled"
    assert cf.attr(final.group(0), "type") == "button", "it presses the main form's own submit"
    agreement = re.search(r"<p\b[^>]*data-guide-agreement[^>]*>(.*?)</p>", dock, re.DOTALL)
    assert agreement and cf.said(agreement.group(1)) == cf.frame(key)["agreement"]
    text = cf.said(dock)
    assert NOTE.format(name=NAME[key]) in text
    assert f"Connect {NAME[key]}" in text


@pytest.mark.parametrize("key", cf.BROKERS)
def test_each_step_is_a_heading_button_with_a_hidden_tick(key):
    for tag, inside in cf.dock_steps(cf.render_frame(key)):
        head = re.search(
            r"<button\b[^>]*data-guide-step-head[^>]*>(.*?)</button>", inside, re.DOTALL
        )
        assert head and cf.attr(head.group(0), "aria-expanded") == "false"
        tick = re.search(
            r"<span\b[^>]*data-guide-tick[^>]*>(.*?)</span>\s*</span>", inside, re.DOTALL
        )
        assert tick and cf.attr(cf.open_tag(tick.group(0)), "hidden") is not None
        assert cf.said(tick.group(1)).endswith(DONE)
        body = re.search(r"<div\b[^>]*data-guide-step-body[^>]*>", inside)
        assert body and cf.attr(body.group(0), "hidden") is not None, tag


@pytest.mark.parametrize("key", cf.BROKERS)
def test_a_blocked_tab_is_said_in_the_guide_with_the_plain_link(key):
    dock = cf.dock(cf.render_frame(key))
    blocked = re.search(
        r'<p\b[^>]*class="[^"]*guide__blocked[^"]*"[^>]*>(.*?)</p>', dock, re.DOTALL
    )
    assert blocked and cf.attr(cf.open_tag(blocked.group(0)), "hidden") is not None
    assert cf.said(blocked.group(1)) == f"{BLOCKED.format(name=NAME[key])} {OPEN_IT_HERE}"
    assert f'href="{URL[key]}"' in blocked.group(1)


@pytest.mark.parametrize("key", cf.BROKERS)
def test_the_guide_me_button_is_hidden_until_the_script_runs(key):
    html = cf.render_frame(key)
    card = html.split("connect-frame__card", 1)[1].split("connect-frame__panel", 1)[0]
    button = re.search(r"<button\b[^>]*data-guide-open[^>]*>(.*?)</button>", card, re.DOTALL)
    assert button, "the button sits in the card"
    assert cf.said(button.group(1)) == GUIDE_ME
    tag = button.group(0)
    assert cf.attr(tag, "hidden") is not None
    assert cf.attr(tag, "type") == "button"
    assert cf.attr(tag, "aria-controls") == "connect-guide"
    assert cf.attr(tag, "aria-expanded") == "false"
    assert cf.attr(tag, "data-shown") == GUIDE_SHOWN


def test_the_frame_no_longer_carries_the_side_window_button():
    """The guide replaces 1306's side window on a connect tab; the upload tab keeps it."""
    for key in cf.registry_keys():
        assert "data-guide-me" not in cf.render_frame(key), key


# ---------- no script, the script, the phone ----------


def test_without_a_script_the_form_and_panel_stand_alone(client):
    html = client.get("/connect/dhan").text
    main = cf.main_of(html)
    assert cf.attr(cf.open_tag(cf.dock(main)), "hidden") is not None
    button = cf.submit_button(main)
    assert " disabled" not in button, "the main button is live without a script"
    assert "connect-frame__panel" in main and "Open Dhan" in cf.said(main)
    css = CSS.read_text(encoding="utf-8")
    rule = re.search(r"\.connect-frame \[hidden\] \{([^}]*)\}", css)
    assert rule and "display: none" in rule.group(1), "a hidden .btn stays hidden"


def test_the_page_loads_the_guide_script_and_no_inline_script(client):
    html = client.get("/connect/dhan").text
    assert re.search(r'<script src="/static/js/connect-guide\.js\?v=', html)
    assert client.get("/static/js/connect-guide.js").status_code == 200
    inline = [
        s
        for s in re.findall(r"<script\b([^>]*)>", cf.main_of(html) + html.split("</main>", 1)[1])
        if "src=" not in s
    ]
    assert not inline, "the connect page runs no inline script"


def test_the_script_does_what_the_ticket_asks():
    js = JS.read_text(encoding="utf-8")
    assert "window.scopeConnectGuide" in js, "it runs once"
    assert "window.open(" in js and "opener = null" in js, "the broker's page in a new tab"
    assert "data-mirror" in js and 'dispatchEvent(new Event("input"' in js, "kept in sync"
    assert "clipboard.readText" in js and "data-paste-blocked" in js, "Paste, and when it's blocked"
    assert "visibilitychange" in js and "is-calling" in js, "Connect lit when he comes back"
    assert "requestSubmit" in js, "the last button presses the main form's own"
    assert "sessionStorage" in js, "the step is kept for the session"
    assert "import " not in js and "require(" not in js, "no dependencies"


def test_the_paste_by_hand_line_goes_once_the_box_is_filled():
    """Page read: the line stayed under a box he had since filled by hand. Mirroring a value into
    a box now hides that box's line (walked in the headless page read too)."""
    js = JS.read_text(encoding="utf-8")
    mirror = js.split("function mirror(", 1)[1].split("\n    }\n", 1)[0]
    assert "data-paste-blocked" in mirror and "note.hidden = true" in mirror


def test_on_a_phone_the_guide_is_a_full_width_sheet():
    css = CSS.read_text(encoding="utf-8")
    base = re.search(r"\.guide-dock \{([^}]*)\}", css)
    assert base and "position: fixed" in base.group(1)
    assert (
        "left: 0" in base.group(1) and "right: 0" in base.group(1) and "bottom: 0" in base.group(1)
    )
    wide = re.search(r"@media \(min-width: 900px\) \{ \.guide-dock \{([^}]*)\}", css)
    assert wide and "top: 0" in wide.group(1) and "left: auto" in wide.group(1)
    lit = re.search(r"\.is-calling \{([^}]*)\}", css)
    assert lit and "outline" in lit.group(1)


# ---------- negative space ----------


@pytest.mark.parametrize("key", cf.BROKERS)
def test_the_guide_says_nothing_of_another_broker(key):
    text = cf.said(cf.dock(cf.render_frame(key)))
    for other in cf.registry_keys():
        if other != key:
            assert cf.frame(other)["name"] not in text, (key, other)


def test_the_guide_never_prints_a_value_he_typed():
    """Its boxes start empty: no value attribute, so a secret is never written into the page."""
    for key in cf.registry_keys():
        for box in _guide_inputs(cf.dock(cf.render_frame(key))):
            assert cf.attr(box, "value") is None, key
