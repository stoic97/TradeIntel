"""The Connect tab of step 2, said once per broker: what the form asks and how he gets it.

Every broker that connects shows the same frame (``templates/connect/_frame.html``): a card on
the left with the form, and on the right the broker's own steps, numbered, each with a title and
a body, and the values he types into the broker's form in boxes he can copy from. A broker is
one entry here; the frame has no copy per broker.

Two ways in, as the founder ruled on the epic (18 Dec 2026, confirmed 19 Dec):

* ``oauth`` (Zerodha, Upstox, Fyers): he makes his own free developer app, pastes its key and secret
  here, then signs in on the broker's own page. The form needs the address the broker sends him
  back to, so the card shows it in a box he copies from.
* ``token`` (Dhan, Groww): he makes an access token on the broker's site and pastes it here.

In every broker's app or token form the app is named "PlusEV Scope", its description is "Trade
review with PlusEV Scope", and the postback address is left empty (the same ruling).

Every broker that connects renders this frame from its own route, through ``connect/broker.html``.
A broker that connects later is one more entry here (OAuth: its ``redirect_path`` is
``/connect/{key}/callback``) and its route; nothing in the frame or its tests counts the brokers.
New words are D9-signed on the ticket that brought the frame; Fyers' entry is in its connect
page's own signed words, set out as steps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.production.api.broker_chip import mask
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
    OAUTH: "You sign in on {whose} own page next. Scope never sees your password.",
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

FAILED = {
    OAUTH: "Scope couldn't connect {name}. Check your API key, API secret and client ID.",
    TOKEN: "Scope couldn't connect {name}. Check your client ID and access token.",
}
"""A connect the broker refused, naming the boxes to check again (D9 on the checks ticket)."""
RECONNECT_FAILED = (
    "Scope couldn't connect {name} again. Check the API key and API secret on your {name} app."
)
"""An OAuth broker's sign-in that failed on a connect again: his kept app is what to check."""
FRESH_TOKEN = "If the token has ended, generate a fresh token on {name} and paste it here."
"""A token broker's answer that the token must be made again. The phrase below is a link to
the broker's token page wherever a refusal says it."""
FRESH_TOKEN_WORDS = "generate a fresh token"
ALREADY = "Your {name} account {account} is already connected. You can see it in Your accounts."
"""The same broker account connected for him already: said by its last four only, with a link
to the list of his connections. One connection per broker stays."""
ACCOUNTS_WORDS = "Your accounts"
ACCOUNTS_HREF = "/account#accounts"


@dataclass(frozen=True)
class ClientIdRule:
    """What a broker's client ID looks like, checked before the broker is asked anything.

    ``refusal`` says what one looks like and where he finds it, never what he typed: a value
    typed into the wrong box can be a full account number. ``upper`` is True where the broker
    writes its IDs in capitals, so "ab1234" is kept as "AB1234"."""

    pattern: str
    refusal: str
    upper: bool = False


class ClientIdRefused(ValueError):
    """His client ID is not the shape his broker's are. ``sentence`` is the page's line."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


@dataclass(frozen=True)
class Refusal:
    """A refusal the Connect frame prints, with one phrase in it linked when ``href`` is set.

    Printed as plain text it is the whole sentence, so a page or a test that reads it as text
    reads the same words."""

    text: str
    words: str = ""
    href: str = ""
    external: bool = False

    def __str__(self) -> str:
        return self.text

    @property
    def parts(self) -> tuple[str, str, str]:
        """The sentence as the words before the link, the link's words, and the words after."""
        at = self.text.lower().find(self.words.lower()) if self.words else -1
        if at < 0:
            return self.text, "", ""
        end = at + len(self.words)
        return self.text[:at], self.text[at:end], self.text[end:]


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
    client_id: ClientIdRule
    redirect_path: str = ""
    today_only: bool = False
    """The broker gives an app only the current day's trades, so his earlier days come from his
    tradebook: after the first sync, step 3 asks once for it (``connect_sync``)."""
    fallback: tuple[str, ...] = ()
    """Under the steps, for a broker whose page may offer only the route Scope can't use: the
    question and the link's words, the link going to the broker's Upload tab."""

    @property
    def name(self) -> str:
        return BY_KEY[self.key].name

    @property
    def url(self) -> str:
        """The broker's page where the token or the app is made: the registry's ``connect_url``."""
        return BY_KEY[self.key].connect_url

    @property
    def token_page(self) -> str:
        """Where a token broker's fresh token is made; an OAuth broker has none."""
        return self.url if self.how == TOKEN else ""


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
        client_id=ClientIdRule(
            r"[A-Z]{1,4}[0-9]{2,6}",
            "That isn't a Zerodha client ID. It's letters then digits, like AB1234, on your Kite "
            "profile.",
            upper=True,
        ),
        today_only=True,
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
            Field("client_id", "Dhan Client ID", "Client ID on your Dhan profile, digits only"),
            Field("token", "Access token", "The token Dhan made for you", secret=True),
        ),
        # Dhan's screens as walked live on rikk's account on 25 Dec 2026: a token is generated
        # with no plan subscribed, Dhan lists it with a copy button and Revoke, and the switch's
        # API Key side asks for a redirect URL and, at consent, a one-time code, so he stays on
        # Access Token.
        steps=(
            Step(
                "Open DhanHQ Trading APIs",
                "The button opens your Dhan profile (log in to Dhan Web if asked). In the left "
                "menu, under Manage Account, tap DhanHQ Trading APIs. No developer sign-up is "
                "needed.",
                done_when=OPENED,
            ),
            Step(
                "Check the switch says Access Token",
                "Open the Generate Access Token / API Key tab. Check the switch at the top right "
                "says Access Token, not API Key. If you see a Redirect URL box, you're on API "
                "Key: tap the switch over to Access Token.",
            ),
            Step(
                "Fill in Dhan's form",
                "Fill in Dhan's boxes as below, then tap Generate Access Token. Dhan's note under "
                "the form is its standard wording for any token. Scope only reads your trades and "
                "never places an order.",
                (
                    Boxed("Application Name", APP_NAME),
                    Boxed("Token validity", "24 Hours", copy=False),
                    Boxed("Postback URL (Optional)", LEAVE_EMPTY, copy=False),
                ),
            ),
            Step(
                "Copy the token and your Client ID",
                "Tap the copy button beside your new token in Dhan's list, and paste it here. "
                "Dhan's list shows when it expires, and you can revoke it there at any time. Your "
                "Client ID is on your Dhan profile, under Profile Details, labelled Client ID. It "
                "is digits only. Don't use the UCC next to it. Then tap Connect Dhan.",
                asks=("token", "client_id"),
            ),
        ),
        expiry=(
            "Dhan's token lasts 24 hours. When it ends, Scope asks you to connect again the next "
            "time you open it: generate a new token, steps 2 to 4 once more."
        ),
        fallback=(
            "Only see API Key on Dhan's page?",
            "Upload your Global Transactions file for now ›",
        ),
        client_id=ClientIdRule(
            r"[0-9]{5,20}",
            # D9-signed on Dhan's connect ticket; changed on rikk's live walk of 25 Dec 2026: the
            # profile shows the Client ID beside the UCC, which traders mistake for it.
            "That isn't a Dhan Client ID. It's the digits labelled Client ID on your Dhan "
            "profile, not the UCC.",
        ),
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
        client_id=ClientIdRule(
            r"[A-Z0-9]{4,12}",
            "That isn't an Upstox user ID. It's your UCC, the letters and digits on your Upstox "
            "profile.",
            upper=True,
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
        client_id=ClientIdRule(
            r"[A-Za-z0-9]{4,20}",
            "That isn't a Groww account ID. It's the letters and digits under Profile, then "
            "Trading preferences, on Groww.",
        ),
        today_only=True,
    ),
    ConnectGuide(
        key="fyers",
        how=OAUTH,
        intro=(
            "Make your own free app on the ",
            "Fyers API dashboard",
            " and paste its details here, then sign in on Fyers' own page.",
        ),
        open_label="Open Fyers API dashboard",
        redirect_path="/connect/fyers/callback",
        fields=(
            Field("app_id", "App ID", "Your Fyers app's App ID"),
            Field("secret_id", "Secret ID", "Your app's Secret ID", secret=True),
            Field(
                "client_id",
                "Fyers client ID",
                "Like AB12345, on your Fyers profile",
                helper=_checked_against("Fyers"),
            ),
        ),
        steps=(
            Step(
                "Sign in to the Fyers API dashboard",
                "Use the button above and sign in with your Fyers login, then open My apps.",
                done_when=OPENED,
            ),
            Step(
                "Create a non-trading app",
                "It's free and needs no static IP. Scope never places an order, so you don't need "
                "a trading app.",
            ),
            Step(
                "Fill in the form",
                "Copy each value into the matching box. Paste the redirect URL exactly. Under "
                "Permissions, choose Transactions Info, which reads your trades and has no order "
                "placement.",
                (
                    Boxed("App name", APP_NAME),
                    Boxed("Redirect URL", REDIRECT),
                    Boxed("Description", APP_DESCRIPTION),
                    Boxed("Webhook", LEAVE_EMPTY, copy=False),
                    Boxed("Permissions", "Transactions Info", copy=False),
                ),
                done_when=REDIRECT_COPIED,
            ),
            Step(
                "Copy your App ID and Secret ID",
                "Accept the terms, tap Create and open the app. Copy the App ID, then the Secret "
                "ID.",
                asks=("app_id", "secret_id"),
            ),
            Step(
                "Continue to Fyers",
                "Paste both here with your Fyers client ID, tap Continue to Fyers and sign in on "
                "Fyers. Fyers then sends you back to Scope.",
                asks=("client_id",),
            ),
        ),
        expiry=(
            "Fyers ends this access each morning around 6:30am, so you sign in on Fyers again "
            "each day you trade."
        ),
        client_id=ClientIdRule(
            r"[A-Z]{1,4}[0-9]{2,8}",
            # Fyers' own, signed with its connect page: it already says the rule.
            "That isn't a Fyers client ID. It's the code on your Fyers profile, letters then "
            "digits.",
            upper=True,
        ),
        today_only=True,
    ),
)

BY_BROKER: dict[str, ConnectGuide] = {g.key: g for g in GUIDES}

DHAN_API_KEY = ConnectGuide(
    key="dhan",
    how=OAUTH,
    intro=(
        "Made an API key on ",
        "Dhan's API page",
        " instead of a token? Paste its key and secret here once, then sign in on Dhan's own page.",
    ),
    open_label="Open Dhan",
    redirect_path="/connect/dhan/callback",
    fields=(
        Field("api_key", "API key", "Your Dhan API key"),
        Field("api_secret", "API secret", "Your Dhan API secret", secret=True),
        Field(
            "client_id",
            "Dhan Client ID",
            "Client ID on your Dhan profile, digits only",
            helper=_checked_against("Dhan"),
        ),
    ),
    # TICKET-1465: Dhan's API Key side as rikk's account showed it on 25 Dec 2026. Its form makes
    # the Redirect URL mandatory, and its consent sign-in asks for his TOTP.
    steps=(
        Step(
            "Set up TOTP on Dhan, once",
            "The button opens your Dhan profile (log in to Dhan Web if asked). Under Manage "
            "Account, tap DhanHQ Trading APIs, then Set-up TOTP, and add it to your authenticator "
            "app. Dhan's sign-in asks for the TOTP code each time you connect.",
            done_when=OPENED,
        ),
        Step(
            "Switch to API Key",
            "Open the Generate Access Token / API Key tab and tap the switch at the top right "
            "over to API Key.",
        ),
        Step(
            "Fill in Dhan's form",
            "Fill in Dhan's boxes as below. Paste the Redirect URL exactly: Dhan refuses the "
            "sign-in if even one character differs. Then generate the key.",
            (
                Boxed("Application Name", APP_NAME),
                Boxed("Redirect URL", REDIRECT),
                Boxed("Postback URL (Optional)", LEAVE_EMPTY, copy=False),
            ),
            done_when=REDIRECT_COPIED,
        ),
        Step(
            "Copy your API key and secret",
            "Dhan shows the API key and the API secret. Copy both here, with your Client ID from "
            "Profile Details: the digits labelled Client ID, not the UCC.",
            asks=("api_key", "api_secret", "client_id"),
        ),
        Step(
            "Continue to Dhan",
            "Tap Continue to Dhan and sign in on Dhan's page with your password and the TOTP "
            "code. Dhan then sends you back to Scope.",
        ),
    ),
    expiry=(
        "Dhan's access lasts 24 hours. When it ends, Scope asks you to sign in on Dhan again: "
        "one tap and Dhan's sign-in, no token to paste."
    ),
    client_id=BY_BROKER["dhan"].client_id,
)
"""Dhan's second way: his own API key and Dhan's consent sign-in. Not in
``GUIDES``: Dhan's entry there, the Access Token way, stays the one shown first."""

DHAN_API_KEY_LINK = ("Made an API key on Dhan instead?", "Connect with your API key ›")
"""Under the token way's steps once the API key way is open, in place of the upload link."""


def possessive(name: str) -> str:
    """A broker's name as its owner: "Zerodha's", and "Fyers'" for a name that ends in s."""
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def check_client_id(key: str, value: str) -> str:
    """His client ID as the broker writes it, or ``ClientIdRefused`` saying what one looks like.

    Every broker's connect route calls this first, before anything is sent to the broker, so a
    mistyped ID is caught on the page with the broker's own example. The value is trimmed, and
    put in capitals where the broker's IDs are."""
    rule = BY_BROKER[key].client_id
    typed = value.strip()
    if rule.upper:
        typed = typed.upper()
    if not re.fullmatch(rule.pattern, typed):
        raise ClientIdRefused(rule.refusal)
    return typed


def failed(key: str) -> str:
    """A connect the broker refused, naming the boxes he should check again."""
    g = BY_BROKER[key]
    return FAILED[g.how].format(name=g.name)


def reconnect_failed(key: str) -> str:
    """An OAuth broker's connect again that failed: the key and secret on his own app."""
    return RECONNECT_FAILED.format(name=BY_BROKER[key].name)


def fresh_token(key: str) -> str:
    """A token broker's answer that the token must be made again."""
    return FRESH_TOKEN.format(name=BY_BROKER[key].name)


def already_connected(key: str, account: str) -> str:
    """The same account is connected already, said by its last four only."""
    return ALREADY.format(name=BY_BROKER[key].name, account=mask(account))


def refusal(key: str, sentence: str) -> Refusal:
    """A route's refusal ready for the frame: "generate a fresh token" links to a token broker's
    token page, and "Your accounts" to the list of his connections. Any other sentence is
    printed as it is."""
    g = BY_BROKER[key]
    low = sentence.lower()
    if g.token_page and FRESH_TOKEN_WORDS in low:
        return Refusal(sentence, FRESH_TOKEN_WORDS, g.token_page, external=True)
    if ACCOUNTS_WORDS.lower() in low:
        return Refusal(sentence, ACCOUNTS_WORDS, ACCOUNTS_HREF)
    return Refusal(sentence)


def frame_for(key: str, base_url: str, guide: ConnectGuide | None = None, action: str = "") -> dict:
    """The frame's words and values for one broker, ready to print.

    ``base_url`` is this Scope's own address as the request saw it, so the redirect URL he
    copies is the one the broker will send him back to. ``guide`` and ``action`` draw a
    broker's second way (Dhan's API key) in place of its entry here, posting to ``action``."""
    g = guide or BY_BROKER[key]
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
        "action": action or f"/connect/{key}",
        "redirect_label": REDIRECT_LABEL.format(name=name) if redirect else "",
        "redirect_url": redirect,
        "redirect_help": REDIRECT_HELP.format(name=name) if redirect else "",
        "fields": g.fields,
        "button": BUTTON[g.how].format(name=name),
        "agreement": AGREEMENT[g.how].format(button=BUTTON[g.how].format(name=name), name=name),
        "hint_empty": HINT_EMPTY,
        "hint_ready": HINT_READY[g.how].format(name=name, whose=possessive(name)),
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
        "ways": BY_KEY[key].ways,
        "fallback": g.fallback,
        "upload_href": f"/upload?broker={key}&mode=upload",
        "fallback_href": f"/upload?broker={key}&mode=upload",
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
