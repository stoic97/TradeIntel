"""The Connect tab of step 2, said once per broker: what the form asks and how he gets it.

Every broker that connects shows the same frame (``templates/connect/_frame.html``): a card on
the left with the form, and on the right the broker's own steps, numbered, each with a title and
a body, and the values he types into the broker's form in boxes he can copy from. A broker is
one entry here; the frame has no copy per broker.

Two ways in, as the founder ruled on the epic (18 Dec 2026, confirmed 19 Dec):

* ``oauth`` (Zerodha, Upstox): he makes his own free developer app, pastes its key and secret
  here, then signs in on the broker's own page. The form needs the address the broker sends him
  back to, so the card shows it in a box he copies from.
* ``token`` (Dhan, Groww): he makes an access token on the broker's site and pastes it here.

In every broker's app or token form the app is named "PlusEV Scope", its description is "Trade
review with PlusEV Scope", and the postback address is left empty (the same ruling).

Only Dhan's connect page is on main; Zerodha's, Upstox's and Groww's routes render this frame
from their own pull requests. A broker that connects later is one more entry here (OAuth: its
``redirect_path`` is ``/connect/{key}/callback``) and its route; nothing in the frame or its
tests counts the brokers. New words are D9-signed on the ticket that brought the frame.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.production.api.brokers import BLOCKED, BY_KEY

OAUTH = "oauth"
TOKEN = "token"

APP_NAME = "PlusEV Scope"
APP_DESCRIPTION = "Trade review with PlusEV Scope"
LEAVE_EMPTY = "Leave empty"

READ_ONLY = "Scope only reads your trades. It never places, changes or cancels an order."
"""The card's line under its heading: the first sentence of Dhan's signed connect footer."""
GUIDE_TIME = "about two minutes"
REDIRECT_LABEL = "Redirect URL for your {name} app"
REDIRECT_HELP = (
    "Paste it into your app exactly as it is. {name} refuses the sign-in if even one character "
    "differs, a slash at the end included."
)
HINT_EMPTY = "Fill in the details above first. The steps show where to find each one."
HINT_READY = {
    OAUTH: "You sign in on {name}'s own page next. Scope never sees your password.",
    TOKEN: "Scope checks this token with {name}, then links your account, read-only.",
}
AGREEMENT = {
    OAUTH: (
        "Pressing {button} is your agreement: Scope reads your {name} trades, read-only, and "
        "never places, changes or cancels an order. Your app's key and secret and each day's key "
        "are kept encrypted and used only to read your trades. You can disconnect at any time."
    ),
    TOKEN: (
        "Pressing {button} is your agreement: Scope reads your {name} trades, read-only, and "
        "never places, changes or cancels an order. Your token is kept encrypted and used only "
        "to read your trades. You can disconnect at any time."
    ),
}
"""What he agrees to, said above the button: pressing it is his consent, with the full text one
tap away in the fold above (founder's ruling of 20 Dec 2026 on the epic)."""
BUTTON = {OAUTH: "Continue to {name}", TOKEN: "Connect {name}"}
CONSENT_SUMMARY = "Before you connect: what Scope keeps, for how long, and how to stop"
"""The line that opens the folded broker consent, above what he agrees to (ruling on the ticket)."""
COPY = "Copy"
COPIED = "Copied"

# The docked guide: "Guide me" opens the broker's page in a new tab and docks the steps here,
# one open at a time, each asking for the values he gets at that step. Its words are D9-signed
# on the ticket that brought it.
GUIDE_ME = "Guide me, step by step"
GUIDE_SHOWN = "Guide showing"
STEP_OF = "Step {k} of {n}"
"""Filled in by the guide's script, so the page itself prints no bare count."""
BACK = "Back"
NEXT = "Next step"
CLOSE = "Close guide"
CLOSE_LABEL = "Close the guide"
PASTE = "Paste"
PASTE_BLOCKED = (
    "Your browser kept Scope from reading what you copied. Tap the box and paste it yourself: "
    "Ctrl+V, or ⌘V on a Mac."
)
GUIDE_NOTE = (
    "{name} opens in a new tab. This guide stays here: switch back to this tab whenever you have "
    "a value to paste."
)
DONE = "Done"
"""Read out beside a step's tick."""

OPENED = "opened"
"""A step that ticks once he has opened the broker's page."""
REDIRECT_COPIED = "redirect"
"""A step that ticks once he has copied the redirect URL."""


@dataclass(frozen=True)
class Field:
    """One box in the card's form. ``name`` is the form field the broker's route reads."""

    name: str
    label: str
    placeholder: str
    helper: str = ""
    secret: bool = False


@dataclass(frozen=True)
class Boxed:
    """A value he types into the broker's own form. ``copy`` is False for a value that is an
    instruction ("Leave empty") or his own (his client ID), not text to paste."""

    label: str
    value: str
    copy: bool = True


REDIRECT = "{redirect}"
"""A boxed value that stands for this Scope's own redirect URL, filled in when the page is drawn."""


@dataclass(frozen=True)
class Step:
    """One of the broker's steps. ``asks`` names the form fields whose values he gets at this
    step: the guide asks for them here. ``done_when`` is what he does at this step that ticks it
    (``OPENED``, ``REDIRECT_COPIED``), on top of filling what it asks; a step with neither ticks
    once a later step has, and the last such step once the form is complete."""

    title: str
    body: str
    boxed: tuple[Boxed, ...] = ()
    asks: tuple[str, ...] = ()
    done_when: str = ""


@dataclass(frozen=True)
class ConnectGuide:
    key: str
    how: str  # OAUTH or TOKEN
    intro: tuple[str, str, str]
    """The card's intro as the words before the link, the link's words, and the words after."""
    open_label: str
    fields: tuple[Field, ...]
    steps: tuple[Step, ...]
    expiry: str
    redirect_path: str = ""

    @property
    def name(self) -> str:
        return BY_KEY[self.key].name

    @property
    def url(self) -> str:
        """The broker's page where the token or the app is made: the registry's ``connect_url``."""
        return BY_KEY[self.key].connect_url


def _app_form(name: str, *, client_id: str = "") -> tuple[Boxed, ...]:
    """The boxes for an OAuth broker's app form, in the order the broker's form asks them."""
    rows = [Boxed("App name", APP_NAME)]
    if client_id:
        rows.append(Boxed(f"{name} client ID", client_id, copy=False))
    rows += [
        Boxed("Redirect URL", REDIRECT),
        Boxed("Postback URL", LEAVE_EMPTY, copy=False),
        Boxed("Description", APP_DESCRIPTION),
    ]
    return tuple(rows)


def _checked_against(name: str) -> str:
    return (
        f"Scope checks it against the account you sign in with, so a different {name} account "
        "can't be linked by mistake."
    )


GUIDES: tuple[ConnectGuide, ...] = (
    ConnectGuide(
        key="zerodha",
        how=OAUTH,
        intro=(
            "Make your own free app on the ",
            "Kite developer console",
            " and paste its details here, then sign in on Zerodha's own page.",
        ),
        open_label="Open Kite developer console",
        redirect_path="/connect/zerodha/callback",
        fields=(
            Field("api_key", "API key", "Your Kite Connect app's API key"),
            Field("api_secret", "API secret", "Your app's API secret", secret=True),
            Field(
                "client_id",
                "Zerodha client ID",
                "Like AB1234, on your Kite profile",
                helper=_checked_against("Zerodha"),
            ),
        ),
        steps=(
            Step(
                "Sign in to the Kite developer console",
                "Use the button above. The console is a separate account from your Kite login: "
                "sign up with the email on your Zerodha account, or log in if you already have "
                "one.",
                done_when=OPENED,
            ),
            Step(
                "Create a free Personal app",
                "On My Apps, tap Create new app and choose Kite Connect Personal. It's free; you "
                "don't need the paid plan.",
            ),
            Step(
                "Fill in the form",
                "Copy each value into the matching box. Paste the redirect URL exactly: Kite "
                "refuses even one extra slash.",
                _app_form("Zerodha", client_id="Yours, from your Kite profile"),
                asks=("client_id",),
                done_when=REDIRECT_COPIED,
            ),
            Step(
                "Copy your API key and secret",
                "Accept the terms, tap Create and open the app. Copy the API key, then tap Show "
                "API secret and copy that too. If the secret isn't there yet, wait a minute and "
                "reload.",
                asks=("api_key", "api_secret"),
            ),
            Step(
                "Continue to Zerodha",
                "Paste the key, the secret and your client ID here, tap Continue to Zerodha and "
                "sign in with your password and 2FA. Zerodha then sends you back to Scope.",
            ),
        ),
        expiry=(
            "Zerodha ends this access each morning around 6am, so you sign in on Zerodha again "
            "each day you trade."
        ),
    ),
    ConnectGuide(
        key="dhan",
        how=TOKEN,
        intro=(
            "Make a token on ",
            "Dhan's API page",
            " and paste it here with your Client ID. Scope reads your trades with it and nothing "
            "else.",
        ),
        open_label="Open Dhan",
        fields=(
            Field("client_id", "Dhan Client ID", "The number on Dhan's API page"),
            Field("token", "Access token", "The token Dhan made for you", secret=True),
        ),
        steps=(
            Step(
                "Open Dhan's API page",
                "Use the button above and log in to Dhan Web. Then your name (top right), My "
                "Profile, DhanHQ Trading APIs. No developer sign-up is needed.",
                done_when=OPENED,
            ),
            Step(
                "Generate an access token",
                "Leave the switch on Access Token and fill in Dhan's form:",
                (
                    Boxed("Application name", APP_NAME),
                    Boxed("Postback URL", LEAVE_EMPTY, copy=False),
                    Boxed("Validity", "The longest Dhan offers", copy=False),
                ),
            ),
            Step(
                "Copy the token and your Client ID",
                "Tap Generate Access Token. Dhan shows the token only once, so keep its page open "
                "while you copy it, and your Client ID from the same page. Paste both here and "
                "tap Connect Dhan.",
                asks=("token", "client_id"),
            ),
        ),
        expiry="When your token expires, you paste a fresh one here.",
    ),
    ConnectGuide(
        key="upstox",
        how=OAUTH,
        intro=(
            "Make your own free app on ",
            "Upstox developer apps",
            " and paste its details here, then sign in on Upstox's own page.",
        ),
        open_label="Open Upstox developer apps",
        redirect_path="/connect/upstox/callback",
        fields=(
            Field("api_key", "API key", "Your Upstox app's API key"),
            Field("api_secret", "API secret", "Your app's API secret", secret=True),
            Field(
                "user_id",
                "Upstox user ID (UCC)",
                "On your Upstox profile",
                helper=_checked_against("Upstox"),
            ),
        ),
        steps=(
            Step(
                "Sign in to Upstox developer apps",
                "Use the button above and log in with your usual Upstox account. Developer apps "
                "are free; there is no plan to choose.",
                done_when=OPENED,
            ),
            Step("Create a new app", "Tap Create New App."),
            Step(
                "Fill in the form",
                "Copy each value into the matching box. Paste the redirect URL exactly: Upstox "
                "refuses even one extra slash.",
                _app_form("Upstox"),
                done_when=REDIRECT_COPIED,
            ),
            Step(
                "Copy your API key and secret",
                "Accept the terms, tap Done and open the app. Copy the API key, then reveal the "
                "API secret and copy it.",
                asks=("api_key", "api_secret"),
            ),
            Step(
                "Continue to Upstox",
                "Paste the key and the secret here with your Upstox user ID (UCC, on your Upstox "
                "profile). Tap Continue to Upstox and sign in. Upstox then sends you back to "
                "Scope.",
                asks=("user_id",),
            ),
        ),
        expiry=(
            "Upstox ends this access each night around 3:30am, so you sign in on Upstox again "
            "each day you trade."
        ),
    ),
    ConnectGuide(
        key="groww",
        how=TOKEN,
        intro=(
            "Make a token on ",
            "Groww's API keys page",
            " and paste it here with your Groww account ID.",
        ),
        open_label="Open Groww",
        fields=(
            Field(
                "client_id",
                "Groww account ID",
                "Your Groww account ID",
                helper="On Groww, under Profile, then Trading preferences.",
            ),
            Field("token", "Access token", "The token Groww made for you", secret=True),
        ),
        steps=(
            Step(
                "Open Groww's API keys page",
                "Use the button above and log in. If Groww asks you to turn on the Trade API "
                "first, accept it and come back to API keys.",
                done_when=OPENED,
            ),
            Step(
                "Generate an access token",
                "Tap Generate access token, name it as below, and copy the token.",
                (Boxed("Token name", APP_NAME),),
                asks=("token",),
            ),
            Step(
                "Find your account ID and connect",
                "Your Groww account ID is under Profile, then Trading preferences. Paste it here "
                "with the token, then tap Connect Groww.",
                asks=("client_id",),
            ),
        ),
        expiry="When your Groww token ends, you make a fresh one and paste it here.",
    ),
)

BY_BROKER: dict[str, ConnectGuide] = {g.key: g for g in GUIDES}


def frame_for(key: str, base_url: str) -> dict:
    """The frame's words and values for one broker, ready to print.

    ``base_url`` is this Scope's own address as the request saw it, so the redirect URL he
    copies is the one the broker will send him back to."""
    g = BY_BROKER[key]
    name = g.name
    redirect = base_url.rstrip("/") + g.redirect_path if g.redirect_path else ""

    def boxed(b: Boxed) -> Boxed:
        return Boxed(b.label, redirect, b.copy) if b.value == REDIRECT else b

    return {
        "key": key,
        "name": name,
        "broker": BY_KEY[key],
        "how": g.how,
        "heading": f"Connect {name}",
        "read_only": READ_ONLY,
        "intro": g.intro,
        "url": g.url,
        "action": f"/connect/{key}",
        "redirect_label": REDIRECT_LABEL.format(name=name) if redirect else "",
        "redirect_url": redirect,
        "redirect_help": REDIRECT_HELP.format(name=name) if redirect else "",
        "fields": g.fields,
        "button": BUTTON[g.how].format(name=name),
        "agreement": AGREEMENT[g.how].format(button=BUTTON[g.how].format(name=name), name=name),
        "hint_empty": HINT_EMPTY,
        "hint_ready": HINT_READY[g.how].format(name=name),
        "panel_title": f"How to connect {name}",
        "time": GUIDE_TIME,
        "open_label": g.open_label,
        "blocked": BLOCKED.format(name=name),
        "steps": tuple(
            Step(s.title, s.body, tuple(boxed(b) for b in s.boxed), s.asks, s.done_when)
            for s in g.steps
        ),
        "field_by_name": {x.name: x for x in g.fields},
        "expiry": g.expiry,
        "consent_summary": CONSENT_SUMMARY,
        "copy_label": COPY,
        "copied_label": COPIED,
        "guide": {
            "open": GUIDE_ME,
            "shown": GUIDE_SHOWN,
            "step_of": STEP_OF,
            "back": BACK,
            "next": NEXT,
            "close": CLOSE,
            "close_label": CLOSE_LABEL,
            "paste": PASTE,
            "paste_blocked": PASTE_BLOCKED,
            "note": GUIDE_NOTE.format(name=name),
            "done": DONE,
        },
    }
