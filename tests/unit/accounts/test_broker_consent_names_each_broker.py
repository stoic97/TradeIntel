"""TICKET-1275: broker consent version 3 names each broker a trader can connect.

Version 2 named Dhan alone, so no other broker's key could be kept under it. Version 3 names
Dhan, Zerodha, Upstox and Groww, each connected as the founder ruled (the founder's ruling
of 18 Dec, epic comment 18500), says for each how long its key lasts and what he does when it
ends, keeps every version 2 sentence that still holds, and stays an unreviewed draft.
``store_key`` keeps a key only for a broker the grant in force names.

The sentences below are typed from the D9 requests on the ticket (comment 18486, amended by
18501; signed by rikk in 18492 and 18502), not read back from consent.py. The key lifetimes come
from each broker's own documentation, read on 18 Dec 2026 (addresses in
docs/product/consent_broker_pull_v1.md).
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.unit.accounts.conftest import a_trader

REPO = Path(__file__).resolve().parents[3]

# --- the words, typed from comments 18486 and 18501 (D9-signed by rikk, 18492 and 18502) ----
WHAT_WE_FETCH_V3 = (
    "Your trades from the broker you connect, Dhan, Zerodha, Upstox or Groww, the good months "
    "and the bad ones alike. Your broker is an outside service, and this connection is the one "
    "place this product talks to it. To fetch, we keep a connection key for your account "
    "between your visits, stored encrypted and never shown, until you disconnect or your "
    "broker's key expires, whichever comes first. When your broker's key expires, we delete our "
    "copy and ask you to connect again. For Zerodha and Upstox we also keep the key and secret "
    "of the app you make there, encrypted and never shown, so each morning you only sign in; "
    "they stay until you disconnect or delete your account."
)
KEY_LIFE = {
    "dhan": (
        "Dhan: your key lasts until the time Dhan gives when you make it, about a day. "
        "When it ends, you make a new one on Dhan and paste it here."
    ),
    "zerodha": (
        "Zerodha: your key lasts until 6am the next morning. "
        "When it ends, you sign in at Zerodha again."
    ),
    "upstox": (
        "Upstox: your key lasts until 3:30am the next morning. "
        "When it ends, you sign in at Upstox again."
    ),
    "groww": (
        "Groww: your key lasts until 6am the next morning. "
        "When it ends, you make a new one on Groww and paste it here."
    ),
}
# How he renews, by the way each broker connects (the 18 Dec ruling).
RENEW = {
    "dhan": "you make a new one on Dhan and paste it here",
    "zerodha": "you sign in at Zerodha again",
    "upstox": "you sign in at Upstox again",
    "groww": "you make a new one on Groww and paste it here",
}
ALL = ["dhan", "zerodha", "upstox", "groww"]
ORDER_SENTENCE = {
    # Version 2's sentence, kept word for word (Pawan's ruling of 16 Nov on the narrower sentence).
    "dhan": (
        "Dhan would only accept an order made with this key from an address you register with "
        "Dhan yourself, and nothing in Scope asks you to."
    ),
    "zerodha": (
        "Zerodha's key could place an order; Scope's connection to Zerodha only ever asks for "
        "your trades."
    ),
    "upstox": (
        "Upstox's key could place an order; Scope's connection to Upstox only ever asks for "
        "your trades."
    ),
    "groww": (
        "Groww's key could place an order; Scope's connection to Groww only ever asks for "
        "your trades."
    ),
}
PROMISE_HEAD = (
    "Read-only: we fetch your trades and nothing else. Scope never places, changes or cancels "
    "an order."
)

# --- version 2, as a grant on it was shown (consent.py on main at 085be99a) -----------------
V2_WHAT_WE_FETCH = (
    "Your trades from Dhan, the good months and the bad ones alike. Dhan is an "
    "outside service, and this connection is the one place this product talks to it. "
    "To fetch, we keep a connection key for your account between your visits, stored "
    "encrypted and never shown, until you disconnect or Dhan's key expires, whichever comes "
    "first. When Dhan's key expires, we delete our copy and ask you to connect again."
)
TITLE = "Fetch my trades from my broker, read-only"
BODY = (
    "This is separate from the file you uploaded. You let us fetch your trades "
    "from your broker each time you open Scope, until you disconnect. Without it you can "
    "still upload files by hand, exactly as before."
)
HOW_OFTEN = "When you open Scope, we fetch the trades you've made since the last time."
HOW_TO_STOP = (
    "Press Disconnect in your settings. Anything held is deleted at once and nothing more "
    "is fetched."
)
AFTER_STOP = (
    "The trades already fetched and the reports built from them stay exactly as they "
    "are. Deleting your account removes the key and everything else, as above."
)


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+|[^\w\s]", text)


# ---------- gate 1: version 3 names each broker, with its key's life ----------


# Changed by hand for 1342: consent version 3.1 (version 3 with Fyers named) is in force and
# reviewed under the founders' switch-on ruling of 20 Dec 2026 (epic 1269, comment 18773). Version 3
# is kept as it was shown, as cs.BROKER_PULL_V3, and these lines pin its words there.
def test_version_3_is_kept_as_it_was_shown_and_version_3_1_is_in_force():
    assert cs.BROKER_PULL_V3.version == "broker-3-draft"
    assert cs.broker_text("broker-3-draft") is cs.BROKER_PULL_V3
    assert cs.version_in_force(s.ConsentPurpose.BROKER_PULL) == "broker-3.1"
    assert cs.BROKER_PULL_V3.reviewed is True and cs.BROKER_PULL.reviewed is True


def test_version_3_names_dhan_zerodha_upstox_and_groww_and_no_other():
    assert [b.key for b in cs.BROKER_PULL_V3.brokers] == ALL
    assert [b.name for b in cs.BROKER_PULL_V3.brokers] == ["Dhan", "Zerodha", "Upstox", "Groww"]
    words = cs.broker_pull_wording(cs.BROKER_PULL_V3)
    for other in ("Angel", "Fyers", "ICICI", "Kotak", "5paisa", "Sahi"):
        assert other not in words, other


@pytest.mark.parametrize("broker", ALL)
def test_each_broker_says_how_long_its_key_lasts_and_how_he_renews_it(broker):
    terms = next(b for b in cs.BROKER_PULL_V3.brokers if b.key == broker)
    assert _tokens(terms.key_life) == _tokens(KEY_LIFE[broker])
    assert RENEW[broker] in terms.key_life
    words = cs.broker_pull_wording(cs.BROKER_PULL_V3)
    assert KEY_LIFE[broker] in words


def test_what_we_fetch_matches_the_d9_words_token_by_token():
    assert _tokens(cs.BROKER_PULL_V3.what_we_fetch) == _tokens(WHAT_WE_FETCH_V3)


def test_every_version_2_sentence_that_still_holds_is_kept():
    text = cs.BROKER_PULL_V3
    assert text.purpose.title == TITLE
    assert text.purpose.body == BODY
    assert text.how_often == HOW_OFTEN
    assert text.how_to_stop == HOW_TO_STOP
    assert text.what_stopping_keeps == AFTER_STOP
    assert text.how_long == cs.CURRENT.how_long
    assert text.promise.startswith(PROMISE_HEAD + " " + ORDER_SENTENCE["dhan"])
    # The one v2 sentence that no longer holds for every broker is replaced, not kept.
    assert "Dhan's key expires" not in cs.broker_pull_wording(cs.BROKER_PULL_V3)


def test_the_wording_a_trader_reads_is_in_this_order():
    words = cs.broker_pull_wording(cs.BROKER_PULL_V3)
    order = [
        "[broker-3-draft] " + TITLE,
        "What we fetch: " + WHAT_WE_FETCH_V3,
        "How long each key lasts: " + " ".join(KEY_LIFE.values()),
        "How often: " + HOW_OFTEN,
        "Promise: " + PROMISE_HEAD,
        "How long: " + cs.CURRENT.how_long,
        "Deletion: " + cs.CURRENT.what_deletion_covers,
        "How to stop: " + HOW_TO_STOP,
        "After you stop: " + AFTER_STOP,
    ]
    places = [words.index(part) for part in order]
    assert places == sorted(places)


def test_version_2_is_kept_as_it_was_shown():
    """A grant on version 2 stored its words on the row; the record of what they were stays."""
    v2 = cs.broker_text("broker-2-draft")
    assert v2 is not None and v2.version == "broker-2-draft"
    assert [b.key for b in v2.brokers] == ["dhan"]
    assert cs.broker_pull_wording(v2) == (
        f"[broker-2-draft] {TITLE}. {BODY} "
        f"What we fetch: {V2_WHAT_WE_FETCH} "
        f"How often: {HOW_OFTEN} "
        f"Promise: {PROMISE_HEAD} {ORDER_SENTENCE['dhan']} "
        f"How long: {cs.CURRENT.how_long} "
        f"Deletion: {cs.CURRENT.what_deletion_covers} "
        f"How to stop: {HOW_TO_STOP} "
        f"After you stop: {AFTER_STOP}"
    )


def test_the_diagnosis_consent_is_untouched():
    # Version 2 (22 Dec 2026) names Google sign-in and the recovery email; no broker's
    # connect moved it.
    assert cs.CURRENT.version == "2"
    assert cs.version_in_force(s.ConsentPurpose.DIAGNOSIS) == "2"


# ---------- gate 5: each broker's read-only sentence is true of its key ----------


@pytest.mark.parametrize("broker", ALL)
def test_each_brokers_order_sentence_is_in_the_promise(broker):
    terms = next(b for b in cs.BROKER_PULL_V3.brokers if b.key == broker)
    assert _tokens(terms.read_only) == _tokens(ORDER_SENTENCE[broker])
    assert terms.read_only in cs.BROKER_PULL_V3.promise


@pytest.mark.parametrize("broker", ["zerodha", "upstox", "groww"])
def test_a_key_that_can_place_orders_is_never_called_read_only(broker):
    """Zerodha's, Upstox's and Groww's daily keys can place orders, so the sentence says so."""
    terms = next(b for b in cs.BROKER_PULL_V3.brokers if b.key == broker)
    assert "could place an order" in terms.read_only
    for overclaim in ("cannot place", "can't place", "read-only key", "no orders"):
        assert overclaim not in terms.read_only.lower()


@pytest.mark.parametrize(
    "never", ["guaranteed", "platform", "signal", "you should", "we recommend", "profitable"]
)
def test_version_3_makes_no_claim(never):
    assert never not in cs.broker_pull_wording(cs.BROKER_PULL_V3).lower()


# ---------- gate 3: store_key keeps a key only for a broker the grant in force names ----------

FILE_KEY = Fernet.generate_key().decode()


def _dev_trader(sess, store, login_id: str) -> m.Trader:
    trader = a_trader(sess, login_id, store, b"his own file\n")
    trader.development_data = True
    sess.flush()
    return trader


def _grant_on(sess, trader: m.Trader, version: str) -> None:
    sess.add(
        m.ConsentEvent(
            trader_id=trader.id,
            purpose=s.ConsentPurpose.BROKER_PULL,
            scope="v1",
            terms_version=version,
            granted=True,
            at=datetime.now(UTC),
            method="web",
            wording_shown=f"[{version}] x",
        )
    )
    sess.flush()


def _store(sess, trader: m.Trader, broker: str) -> None:
    bc.store_key(
        sess,
        trader,
        broker,
        secrets.token_urlsafe(32),
        FILE_KEY,
        expires_at=datetime.now(UTC) + timedelta(hours=20),
    )


def _kept(sess, trader: m.Trader) -> list[str]:
    return sorted(
        sess.scalars(
            select(m.BrokerConnection.broker).where(m.BrokerConnection.trader_id == trader.id)
        ).all()
    )


def test_a_version_2_grant_cannot_store_a_zerodha_key(engine, store):
    with make_session(engine) as sess:
        trader = _dev_trader(sess, store, "on-v2")
        _grant_on(sess, trader, "broker-2-draft")
        with pytest.raises(bc.NoConsentInForce):
            _store(sess, trader, "zerodha")
        assert _kept(sess, trader) == []


def test_version_2_names_dhan_alone():
    v2 = cs.broker_text("broker-2-draft")
    assert v2 is not None
    assert v2.names("dhan")
    assert not v2.names("zerodha") and not v2.names("upstox")
    assert cs.broker_text("broker-1-draft") is None
    assert cs.broker_text("no-such-version") is None


# Changed by hand for 1342: a key is kept only under a grant on the version in force, now 3.1,
# which names every broker version 3 named (and Fyers, pinned in test_broker_consent_names_fyers.py).
def test_a_grant_in_force_stores_a_key_for_each_broker_version_3_names(engine, store):
    with make_session(engine) as sess:
        trader = _dev_trader(sess, store, "on-v3")
        bc.grant(sess, trader)
        for broker in ALL:
            _store(sess, trader, broker)
        assert _kept(sess, trader) == sorted(ALL)


# Changed by hand for 1342: the version in force (3.1) names Fyers, so Fyers leaves this list;
# a grant on version 3 itself no longer keeps any key (test_broker_consent_names_fyers.py).
@pytest.mark.parametrize("broker", ["angelone", "sahi", "", "Zerodha"])
def test_a_version_3_grant_refuses_a_broker_it_does_not_name(engine, store, broker):
    with make_session(engine) as sess:
        trader = _dev_trader(sess, store, f"unnamed-{broker or 'blank'}")
        bc.grant(sess, trader)
        with pytest.raises(bc.NoConsentInForce):
            _store(sess, trader, broker)
        assert _kept(sess, trader) == []


def test_the_refusal_never_carries_the_key(engine, store):
    key = secrets.token_urlsafe(32)
    with make_session(engine) as sess:
        trader = _dev_trader(sess, store, "refused")
        bc.grant(sess, trader)
        with pytest.raises(bc.NoConsentInForce) as refused:
            bc.store_key(
                sess,
                trader,
                "angelone",
                key,
                FILE_KEY,
                expires_at=datetime.now(UTC) + timedelta(hours=20),
            )
        assert key not in str(refused.value) and key not in repr(refused.value)


# ---------- gates 2 and 4: the documents ----------

CONSENT_DOC = REPO / "docs/product/consent_broker_pull_v1.md"
FLOW_MAP = REPO / "docs/runbooks/data-flow-map.md"


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    rest = text[start + len(heading) :]
    nxt = re.search(r"^#{1,3} ", rest, flags=re.M)
    return rest[: nxt.start()] if nxt else rest


def test_the_consent_doc_quotes_each_brokers_own_key_lifetime_with_its_address_and_date():
    section = _section(
        CONSENT_DOC.read_text(encoding="utf-8"), "### How long each supported broker's key lasts"
    )
    rows = {
        "Zerodha": ("https://kite.trade/docs/connect/v3/user/", "6 AM"),
        "Upstox": ("https://upstox.com/developer/api-documentation/get-token/", "3:30 AM"),
        "Groww": ("https://groww.in/trade-api/docs/curl", "6:00 AM"),
    }
    for broker, (address, figure) in rows.items():
        line = next((ln for ln in section.splitlines() if ln.startswith(f"| {broker}")), "")
        assert address in line, broker
        assert figure in line, broker
        assert "18 Dec 2026" in line, broker
    # The kept app key and secret (the 18 Dec ruling) is said once, with what it can't do alone.
    assert "secret" in section and "18500" in section


def test_the_data_flow_map_has_a_row_per_broker_service_and_item_2_names_them():
    text = FLOW_MAP.read_text(encoding="utf-8")
    systems = _section(text, "## The systems")
    for service in (
        "Dhan's trading API",
        "Zerodha's Kite Connect API",
        "Upstox's API",
        "Groww's Trade API",
    ):
        assert any(ln.startswith(f"| {service}") for ln in systems.splitlines()), service
    item_2 = _section(text, "## Release-gate item 2")
    for name in ("Dhan", "Zerodha", "Upstox", "Groww"):
        assert name in item_2, name
    assert "no outbound HTTP client in the\nruntime dependencies" not in item_2
