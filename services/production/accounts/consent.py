"""The consent text and the ledger rules (thesis 19.3, PRD 10).

PRD section 10's release gate says the consent text is published only after the
data-flow map is written and verified and the deletion runbook has been executed
end to end. ``require_reviewed`` refuses an unreviewed version for a real account:
it can be shown to a development-data account and in tests, and nowhere else.

Version 1 was reviewed on 22 October 2026: the deletion runbook was run on the
server through the page (logged in /srv/scope/data/deletion-log.md on the server, never
in git: TICKET-930), the data-flow map was
corrected to the weekly backups the server actually keeps, and the rendered page
was read against that map by Rikk, who did not write it. Any change to the
wording below is a new version, unreviewed until someone reads it again.

Version 2, 22 Dec 2026: version 1's words with Continue with Google and the recovery email named
in two places, what we store and who can access it; every other sentence is version 1's. Signed
in the research seat by rikk, founder, in place of Pawan, by the founders' ruling of that day,
recorded on the ticket with the wording he signed. A new version, so every trader is asked again
(a grant counts only against the text in force).

Each purpose is a separate decision. Only DIAGNOSIS is required for the product to
run; refusing any other never degrades what the trader gets. The exact wording shown
is stored on each ledger row, so a question about what someone agreed to is answered
from the row rather than from whatever the template says today.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Protocol, TypeVar

from services.shared.schemas import scope_v1 as s


class UnreviewedConsentText(Exception):
    """A draft consent version, asked for by a real account."""


@dataclass(frozen=True)
class Purpose:
    key: str
    enum: s.ConsentPurpose
    title: str
    body: str
    required: bool


@dataclass(frozen=True)
class ConsentText:
    version: str
    reviewed: bool
    what_we_store: str
    how_long: str
    who_can_access: str
    what_deletion_covers: str
    what_deletion_cannot_undo: str
    purposes: tuple[Purpose, ...]

    def purpose(self, key: str) -> Purpose:
        return next(p for p in self.purposes if p.key == key)


CURRENT = ConsentText(
    version="2",
    reviewed=True,
    what_we_store=(
        "The file you upload, exactly as your broker produced it. The reconstruction "
        "we build from it — your trades matched into round trips. And the Journals "
        "written from those trades. We also record which lines you open and how long "
        "you read them, so that a later version can put the lines that matter to you "
        "first; that is a record of what you read, never of anything you type. "
        "If you sign in with Google, we keep your Google account's id and email, to know "
        "it's you, and nothing else from Google. If you add a recovery email, we keep it to "
        "send you a password reset link and use it for nothing else. "
        "Nothing else about you."
    ),
    how_long="Until you delete it.",
    who_can_access=(
        "The two people who run the product: the founder, and the engineer who runs "
        "the server. No third party receives the file, and no external service "
        "touches anything derived from it — there is no analytics and no error "
        "reporting. Two services see a little of you, and only if you choose them: "
        "Google, when you sign in with it, and Resend, which sends the confirming and "
        "reset emails to the email you add. Neither receives anything of your trades. "
        "If that ever changes, this page names the service before it does."
    ),
    what_deletion_covers=(
        "The file, every artefact derived from it, and every Journal. Backups roll "
        "off within 30 days, so your data is gone from those too. What we keep is "
        "the record that you consented and the record that you deleted — the proof "
        "that both happened."
    ),
    what_deletion_cannot_undo=(
        "Your file and everything derived from it can be deleted at any time. What "
        "cannot be undone is that looking at your data informed decisions we have "
        "already made about the engine. This is the same as any research "
        "partnership, and we say so plainly."
    ),
    purposes=(
        Purpose(
            key="diagnosis",
            enum=s.ConsentPurpose.DIAGNOSIS,
            title="Process my tradebook to produce my own record",
            body=(
                "We read your file, reconstruct your trades, and show you what they "
                "say. This is the product: without it there is nothing to run."
            ),
            required=True,
        ),
        Purpose(
            key="engine_testing",
            enum=s.ConsentPurpose.ENGINE_TESTING,
            title="Use my tradebook to check and calibrate the engine",
            body=(
                "Your history helps us find out where our reconstruction and our "
                "measurements are wrong. We do this by running our own code against "
                "your trades and comparing what it says with what your file shows. "
                "You can refuse this and still get everything else, exactly as it is."
            ),
            required=False,
        ),
    ),
)


CURRENT_V3 = dataclasses.replace(
    CURRENT,
    version="3",
    reviewed=False,
    what_we_store=CURRENT.what_we_store.replace(
        "If you add a recovery email, we keep it to send you a password reset link and use it for "
        "nothing else. ",
        "A recovery email is optional, and nothing asks for it when you sign up. If you add one on "
        'your Account page, we keep it to send you a password reset link, and the "Your day is '
        'in" email only if you switch that on. Remove it on your Account page and it is deleted '
        "at once. ",
    ),
)
"""Version 3: version 2 with the recovery email's sentence made exact: optional, never asked at
sign-up, used for the reset link and for the day-in email only when he switches that on, and
deleted the moment he removes it. Every other sentence is version 2's, word for word. A draft,
not in force: ``version_in_force`` stays on version 2 until the switch-on makes this the text in
force, reviewed."""


_GOOGLE_V3 = (
    "If you sign in with Google, we keep your Google account's id and email, to know it's you, "
    "and nothing else from Google. "
)

CURRENT_V4 = dataclasses.replace(
    CURRENT_V3,
    version="4",
    reviewed=False,
    what_we_store=CURRENT_V3.what_we_store.replace(
        _GOOGLE_V3,
        "If you sign in with Google, Google learns that you use Scope. We keep your Google "
        "account's id and email, for signing in and for recovery only, and nothing else from "
        "Google. If you sign up with Google, its email is your recovery email. ",
    ),
)
"""Version 4: version 3 with the Google sentence made exact: Google learns that he uses Scope,
and Scope keeps the Google id and email for signing in and recovery only; a Google sign-up's
email is its recovery email. Every other sentence is version 3's, word for word. A draft, not in
force, until the switch-on makes it the text in force, reviewed."""


class _Reviewable(Protocol):
    """A consent wording with a version and whether it has been reviewed."""

    @property
    def version(self) -> str: ...
    @property
    def reviewed(self) -> bool: ...


_Text = TypeVar("_Text", bound=_Reviewable)


def require_reviewed(text: _Text, *, development_data: bool) -> _Text:
    """Gate for anything a real trader reads.

    A development-data account may see a draft, because that is how the draft gets
    walked before review. A real account may not: the wording is a promise, and an
    unreviewed promise is one nobody has checked we can keep.
    """
    if text.reviewed or development_data:
        return text
    raise UnreviewedConsentText(
        f"consent text {text.version} has not been reviewed (PRD 10 release gate, "
        "step 4; counsel sign-off gates accepting tradebooks). Review it, set "
        "reviewed=True and bump the version before a partner account sees it."
    )


def wording_for(purpose: Purpose, text: ConsentText = CURRENT) -> str:
    """Exactly what the trader read for this purpose, stored on his ledger row."""
    return (
        f"[{text.version}] {purpose.title}. {purpose.body} "
        f"What we store: {text.what_we_store} "
        f"How long: {text.how_long} "
        f"Who can access it: {text.who_can_access} "
        f"Deletion: {text.what_deletion_covers} {text.what_deletion_cannot_undo}"
    )


# --- TICKET-896: consent for a recurring, read-only broker pull -----------------------
# A separate decision from the diagnosis consent, with its own words and its own version.
# CURRENT (version "1") is not touched, so nobody is asked to agree to it again. This text
# is a DRAFT: require_reviewed refuses it for a real account until someone who did not
# write it has read it against the connector, and the order/modify/cancel rejection
# test (901 note, step 3) has passed on a consenting account, and set reviewed=True.
#
# Version 2 (TICKET-1186, the build of TICKET-1062's ruling B): the key is kept, encrypted,
# between visits until he disconnects or Dhan's key expires, so "only while a fetch is running"
# is replaced with the sentences D9-signed on TICKET-1186. Still a draft, for the reason above.
#
# Version 3 (the broker-connect epic): names Dhan, Zerodha, Upstox and Groww, says how long each
# one's key lasts and what he does when it ends, and adds an order sentence for each broker whose
# key could place an order. How each broker connects is the founder's ruling of 18 Dec on the
# epic: for Zerodha and Upstox Scope also keeps the key and secret of
# the app he makes there, so each morning he only signs in. Version 2 stays below, as it was shown,
# because a grant on it is answered from its own words.
#
# Reviewed: rikk, as founder, 20 Dec 2026 (the founders' amended switch-on ruling on the epic).
# A real account may grant it now. A broker's Connect opens to every trader once its connect
# page is on main, and each connect page lands with its GET-only client allow-list and its
# order-rejection test in CI; the live check on staging is a UAT line after merge. The version
# keeps its name: the words did not change, and grants already given are stored against it.
#
# Version 3.1 (Connect Fyers): version 3's words with Fyers named in them, the way version 3 names
# its brokers. Three places change, and nothing else: Fyers in the list of brokers he can connect;
# Fyers beside Zerodha and Upstox where Scope keeps the app's key and secret (he makes a free app
# on Fyers' API dashboard and signs in each morning, as for Zerodha); and Fyers' own line on how
# long its key lasts and on what its key could do, in version 3's form. Every other sentence is
# version 3's, word for word, and version 3 stays below as it was shown, because a grant on it is
# answered from its own words. A new version, not an amendment, because version 3 is reviewed
# for real accounts on the broker-connect epic and grants on it are stored against its words.
# Reviewed with version 3 under the founders' switch-on ruling of 20 Dec 2026 on the epic: a
# broker's connect is open to every trader once its page is on main with its GET-only client
# and its order-rejection test in CI; the live check on staging is a UAT line after merge.
#
# Version 4 (TICKET-1338, the after-close sync): version 3.1's words with two sentences changed,
# because a server job fetches each live connection after each trading day, with nobody signed
# in: "How often", and the purpose's sentence on what he lets us do. Every other sentence is
# version 3.1's, word for word, the Fyers line included, and version 3.1 stays in force until
# switch-on. Its D9 is signed on the ticket. Not reviewed: it is a draft and not
# in force, so no grant is asked on it and the after-close sync fetches for nobody until the
# switch-on makes it the text in force, reviewed.

READ_ONLY_HEAD = (
    "Read-only: we fetch your trades and nothing else. Scope never places, changes or "
    "cancels an order."
)
DHAN_ORDER_SENTENCE = (
    "Dhan would only accept an order made with this key from an "
    "address you register with Dhan yourself, and nothing in Scope asks you to."
)
READ_ONLY_PROMISE = f"{READ_ONLY_HEAD} {DHAN_ORDER_SENTENCE}"
"""Version 2's promise (Pawan's ruling of 16 Nov on the narrower sentence)."""


@dataclass(frozen=True)
class BrokerTerms:
    """One broker a broker-pull text names: how long its key lasts, and what its key could do.

    ``key`` is the broker's key in the step-1 broker registry and in ``broker_connection.broker``.
    """

    key: str
    name: str
    key_life: str
    read_only: str


@dataclass(frozen=True)
class BrokerPullText:
    version: str
    reviewed: bool
    purpose: Purpose
    what_we_fetch: str
    how_often: str
    how_long: str
    how_to_stop: str
    what_stopping_keeps: str
    brokers: tuple[BrokerTerms, ...]
    promise: str
    after_close: bool = False
    """Whether these words tell him Scope also fetches after each trading day, with nobody signed
    in. The after-close sync fetches only for a grant on a text that says so."""
    apps_kept: tuple[str, ...] = ()
    """The brokers whose app key and secret these words say Scope keeps. A grant on this text
    keeps an app for these brokers and no other (``broker_connection.store_app``)."""

    def names(self, broker: str) -> bool:
        """Whether this text names the broker, so a grant on it may keep that broker's key."""
        return any(b.key == broker for b in self.brokers)

    def keeps_app(self, broker: str) -> bool:
        """Whether these words say Scope keeps the key and secret of his app at this broker."""
        return broker in self.apps_kept


_BROKER_PULL_PURPOSE = Purpose(
    key="broker_pull",
    enum=s.ConsentPurpose.BROKER_PULL,
    title="Fetch my trades from my broker, read-only",
    body=(
        "This is separate from the file you uploaded. You let us fetch your trades "
        "from your broker each time you open Scope, until you disconnect. Without it you can "
        "still upload files by hand, exactly as before."
    ),
    required=False,
)
_HOW_OFTEN = "When you open Scope, we fetch the trades you've made since the last time."
_HOW_OFTEN_V4 = (
    "After each trading day, and when you open Scope, we fetch the trades you've made since the "
    "last time."
)
_HOW_TO_STOP = (
    "Press Disconnect in your settings. Anything held is deleted at once and nothing more "
    "is fetched."
)
_WHAT_STOPPING_KEEPS = (
    "The trades already fetched and the reports built from them stay exactly as they "
    "are. Deleting your account removes the key and everything else, as above."
)

BROKER_PULL_V2 = BrokerPullText(
    version="broker-2-draft",
    reviewed=False,
    purpose=_BROKER_PULL_PURPOSE,
    what_we_fetch=(
        "Your trades from Dhan, the good months and the bad ones alike. Dhan is an "
        "outside service, and this connection is the one place this product talks to it. "
        "To fetch, we keep a connection key for your account between your visits, stored "
        "encrypted and never shown, until you disconnect or Dhan's key expires, whichever comes "
        "first. When Dhan's key expires, we delete our copy and ask you to connect again."
    ),
    how_often=_HOW_OFTEN,
    how_long=CURRENT.how_long,
    how_to_stop=_HOW_TO_STOP,
    what_stopping_keeps=_WHAT_STOPPING_KEEPS,
    brokers=(BrokerTerms(key="dhan", name="Dhan", key_life="", read_only=DHAN_ORDER_SENTENCE),),
    promise=READ_ONLY_PROMISE,
)

_BROKERS_V3 = (
    BrokerTerms(
        key="dhan",
        name="Dhan",
        key_life=(
            "Dhan: your key lasts until the time Dhan gives when you make it, about a day. "
            "When it ends, you make a new one on Dhan and paste it here."
        ),
        read_only=DHAN_ORDER_SENTENCE,
    ),
    BrokerTerms(
        key="zerodha",
        name="Zerodha",
        key_life=(
            "Zerodha: your key lasts until 6am the next morning. "
            "When it ends, you sign in at Zerodha again."
        ),
        read_only=(
            "Zerodha's key could place an order; Scope's connection to Zerodha only ever asks "
            "for your trades."
        ),
    ),
    BrokerTerms(
        key="upstox",
        name="Upstox",
        key_life=(
            "Upstox: your key lasts until 3:30am the next morning. "
            "When it ends, you sign in at Upstox again."
        ),
        read_only=(
            "Upstox's key could place an order; Scope's connection to Upstox only ever asks "
            "for your trades."
        ),
    ),
    BrokerTerms(
        key="groww",
        name="Groww",
        key_life=(
            "Groww: your key lasts until 6am the next morning. "
            "When it ends, you make a new one on Groww and paste it here."
        ),
        read_only=(
            "Groww's key could place an order; Scope's connection to Groww only ever asks "
            "for your trades."
        ),
    ),
)

BROKER_PULL_V3 = BrokerPullText(
    version="broker-3-draft",
    reviewed=True,  # rikk, as founder, 20 Dec 2026
    purpose=_BROKER_PULL_PURPOSE,
    what_we_fetch=(
        "Your trades from the broker you connect, Dhan, Zerodha, Upstox or Groww, the good "
        "months and the bad ones alike. Your broker is an outside service, and this connection "
        "is the one place this product talks to it. To fetch, we keep a connection key for your "
        "account between your visits, stored encrypted and never shown, until you disconnect or "
        "your broker's key expires, whichever comes first. When your broker's key expires, we "
        "delete our copy and ask you to connect again. For Zerodha and Upstox we also keep the "
        "key and secret of the app you make there, encrypted and never shown, so each morning "
        "you only sign in; they stay until you disconnect or delete your account."
    ),
    how_often=_HOW_OFTEN,
    how_long=CURRENT.how_long,
    how_to_stop=_HOW_TO_STOP,
    what_stopping_keeps=_WHAT_STOPPING_KEEPS,
    brokers=_BROKERS_V3,
    promise=" ".join([READ_ONLY_HEAD, *(b.read_only for b in _BROKERS_V3)]),
    apps_kept=("zerodha", "upstox"),
)

FYERS_TERMS = BrokerTerms(
    key="fyers",
    name="Fyers",
    key_life=(
        "Fyers: your key lasts until 6:30am the next morning. "
        "When it ends, you sign in at Fyers again."
    ),
    read_only=(
        "Fyers' key could place an order; Scope's connection to Fyers only ever asks "
        "for your trades."
    ),
)
_BROKERS_V3_1 = (*_BROKERS_V3, FYERS_TERMS)

BROKER_PULL = BrokerPullText(
    version="broker-3.1",
    reviewed=True,
    purpose=_BROKER_PULL_PURPOSE,
    what_we_fetch=BROKER_PULL_V3.what_we_fetch.replace(
        "Dhan, Zerodha, Upstox or Groww", "Dhan, Zerodha, Upstox, Groww or Fyers"
    ).replace("For Zerodha and Upstox we", "For Zerodha, Upstox and Fyers we"),
    how_often=BROKER_PULL_V3.how_often,
    how_long=BROKER_PULL_V3.how_long,
    how_to_stop=BROKER_PULL_V3.how_to_stop,
    what_stopping_keeps=BROKER_PULL_V3.what_stopping_keeps,
    brokers=_BROKERS_V3_1,
    promise=" ".join([READ_ONLY_HEAD, *(b.read_only for b in _BROKERS_V3_1)]),
    apps_kept=("zerodha", "upstox", "fyers"),
)
"""Version 3.1, in force: version 3 with Fyers named. Reviewed (see the note above version 3)."""

DHAN_API_KEY_TERMS = dataclasses.replace(
    _BROKERS_V3[0],
    key_life=(
        "Dhan: your key lasts until the time Dhan gives when you make it, about a day. When it "
        "ends, you make a new one on Dhan and paste it here, or, if you connected with your own "
        "API key, you sign in at Dhan again."
    ),
)

BROKER_PULL_V3_2 = dataclasses.replace(
    BROKER_PULL,
    version="broker-3.2",
    reviewed=False,
    what_we_fetch=BROKER_PULL.what_we_fetch.replace(
        "For Zerodha, Upstox and Fyers we",
        "For Zerodha, Upstox and Fyers, and for Dhan when you connect it with your own API key, we",
    ),
    brokers=(DHAN_API_KEY_TERMS, *_BROKERS_V3_1[1:]),
    apps_kept=("zerodha", "upstox", "fyers", "dhan"),
)
"""Version 3.2 (Dhan's API key way): version 3.1 with Dhan named where Scope keeps
an app's key and secret, and Dhan's key line saying he signs in again when he connected with his
API key. Every other sentence is 3.1's, word for word. A draft, not in force: its D9 is requested
on the ticket, and Dhan's API key way stays closed until the switch-on makes it the text in
force, reviewed. Version 4 (also a draft) is 3.1's words and keeps no Dhan app: whichever of the
two is switched on second carries the other's change first."""

BROKER_PULL_V4 = dataclasses.replace(
    BROKER_PULL,
    version="broker-4",
    reviewed=False,
    purpose=dataclasses.replace(
        _BROKER_PULL_PURPOSE,
        body=(
            "This is separate from the file you uploaded. You let us fetch your trades from your "
            "broker after each trading day, and when you open Scope, until you disconnect. Without "
            "it you can still upload files by hand, exactly as before."
        ),
    ),
    how_often=_HOW_OFTEN_V4,
    after_close=True,
)
"""Version 4: version 3.1 with the after-close sync in its two changed sentences. A draft, not in
force, until switch-on (see the note above version 4)."""

_BROKER_TEXTS = {
    t.version: t
    for t in (BROKER_PULL_V2, BROKER_PULL_V3, BROKER_PULL, BROKER_PULL_V3_2, BROKER_PULL_V4)
}


def broker_text(version: str) -> BrokerPullText | None:
    """The broker text a grant on ``version`` was shown, or None for one not kept (version 1)."""
    return _BROKER_TEXTS.get(version)


def broker_pull_wording(text: BrokerPullText = BROKER_PULL) -> str:
    """Exactly what the trader read for the broker connection, stored on his ledger row."""
    lives = " ".join(b.key_life for b in text.brokers if b.key_life)
    return (
        f"[{text.version}] {text.purpose.title}. {text.purpose.body} "
        f"What we fetch: {text.what_we_fetch} "
        + (f"How long each key lasts: {lives} " if lives else "")
        + f"How often: {text.how_often} "
        f"Promise: {text.promise} "
        f"How long: {text.how_long} "
        f"Deletion: {CURRENT.what_deletion_covers} "
        f"How to stop: {text.how_to_stop} "
        f"After you stop: {text.what_stopping_keeps}"
    )


def version_in_force(purpose: s.ConsentPurpose) -> str:
    """The version a grant for this purpose has to carry to count today."""
    return BROKER_PULL.version if purpose is s.ConsentPurpose.BROKER_PULL else CURRENT.version
