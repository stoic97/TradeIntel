"""TICKET-1342: broker consent version 3.1 names Fyers, the way version 3 names its brokers.

A Fyers key may be kept only under a grant on a text that names Fyers (``store_key`` and
``store_app`` check ``names``). Version 3 names Dhan, Zerodha, Upstox and Groww. Version 3.1 is
version 3 with Fyers named in it, in three places and no others: the list of brokers he can
connect, the sentence on the app's key and secret Scope keeps (he makes a free app on Fyers' API
dashboard and signs in each morning, as for Zerodha), and Fyers' own key-life and order lines in
version 3's form. Every other sentence is version 3's, word for word. It is reviewed under the
founders' switch-on ruling of 20 Dec 2026 (epic 1269, comment 18773).

The new words are typed below from the D9 request on this ticket, not read back from consent.py.
Version 3's own words are pinned in test_broker_consent_names_each_broker.py. Fyers' key life is
Fyers' documentation: "Access tokens expire daily at 6:30 AM"
(https://fyers.in/api-docs/v3/api/authentication/individual-app/, read 20 Dec 2026).
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.unit.accounts.conftest import a_trader

WHAT_WE_FETCH_V3_1 = (
    "Your trades from the broker you connect, Dhan, Zerodha, Upstox, Groww or Fyers, the good "
    "months and the bad ones alike. Your broker is an outside service, and this connection is the "
    "one place this product talks to it. To fetch, we keep a connection key for your account "
    "between your visits, stored encrypted and never shown, until you disconnect or your "
    "broker's key expires, whichever comes first. When your broker's key expires, we delete our "
    "copy and ask you to connect again. For Zerodha, Upstox and Fyers we also keep the key and "
    "secret of the app you make there, encrypted and never shown, so each morning you only sign "
    "in; they stay until you disconnect or delete your account."
)
FYERS_KEY_LIFE = (
    "Fyers: your key lasts until 6:30am the next morning. When it ends, you sign in at Fyers again."
)
FYERS_ORDER_SENTENCE = (
    "Fyers' key could place an order; Scope's connection to Fyers only ever asks for your trades."
)
FILE_KEY = Fernet.generate_key().decode()


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+|[^\w\s]", text)


def test_version_3_1_is_in_force_and_reviewed():
    assert cs.BROKER_PULL.version == "broker-3.1"
    assert cs.version_in_force(s.ConsentPurpose.BROKER_PULL) == "broker-3.1"
    assert cs.BROKER_PULL.reviewed is True
    assert cs.require_reviewed(cs.BROKER_PULL, development_data=False) is cs.BROKER_PULL
    assert cs.broker_text("broker-3.1") is cs.BROKER_PULL


def test_version_3_1_names_fyers_after_version_3s_brokers():
    assert [b.key for b in cs.BROKER_PULL.brokers] == [
        "dhan",
        "zerodha",
        "upstox",
        "groww",
        "fyers",
    ]
    assert cs.BROKER_PULL.names("fyers")
    assert not cs.BROKER_PULL_V3.names("fyers")


def test_the_new_words_are_the_requested_ones_token_by_token():
    assert _tokens(cs.BROKER_PULL.what_we_fetch) == _tokens(WHAT_WE_FETCH_V3_1)
    fyers = next(b for b in cs.BROKER_PULL.brokers if b.key == "fyers")
    assert (fyers.name, fyers.key_life, fyers.read_only) == (
        "Fyers",
        FYERS_KEY_LIFE,
        FYERS_ORDER_SENTENCE,
    )
    assert cs.BROKER_PULL.promise.endswith(" " + FYERS_ORDER_SENTENCE)


def test_every_other_sentence_is_version_3s_word_for_word():
    v3, v31 = cs.BROKER_PULL_V3, cs.BROKER_PULL
    assert v31.purpose == v3.purpose
    for part in ("how_often", "how_long", "how_to_stop", "what_stopping_keeps"):
        assert getattr(v31, part) == getattr(v3, part), part
    assert v31.brokers[:4] == v3.brokers
    assert v31.promise == v3.promise + " " + FYERS_ORDER_SENTENCE
    # The what-we-fetch paragraph differs from version 3's only by the two Fyers insertions.
    changed = [
        (a, b)
        for a, b in zip(_sentences(v3.what_we_fetch), _sentences(v31.what_we_fetch), strict=True)
        if a != b
    ]
    assert [b for _, b in changed] == [
        "Your trades from the broker you connect, Dhan, Zerodha, Upstox, Groww or Fyers, the good "
        "months and the bad ones alike.",
        "For Zerodha, Upstox and Fyers we also keep the key and secret of the app you make there, "
        "encrypted and never shown, so each morning you only sign in; they stay until you "
        "disconnect or delete your account.",
    ]


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=\.) ", text)


def test_the_wording_he_reads_carries_fyers_key_life_last():
    words = cs.broker_pull_wording()
    assert words.startswith("[broker-3.1] ")
    lives = words[words.index("How long each key lasts: ") : words.index(" How often: ")]
    assert lives.endswith(FYERS_KEY_LIFE)


@pytest.mark.parametrize(
    "never", ["guaranteed", "platform", "signal", "you should", "we recommend", "profitable"]
)
def test_version_3_1_makes_no_claim(never):
    assert never not in cs.broker_pull_wording().lower()


def test_a_key_that_could_place_an_order_is_never_called_read_only():
    fyers = next(b for b in cs.BROKER_PULL.brokers if b.key == "fyers")
    for overclaim in ("cannot place", "can't place", "read-only key", "no orders"):
        assert overclaim not in fyers.read_only.lower()


def test_a_grant_on_version_3_1_keeps_a_fyers_key_and_one_on_version_3_does_not(engine, store):
    with make_session(engine) as sess:
        on_v31 = a_trader(sess, "on-v31", store, b"his own file\n")
        bc.grant(sess, on_v31)
        bc.store_key(
            sess,
            on_v31,
            "fyers",
            secrets.token_urlsafe(32),
            FILE_KEY,
            expires_at=datetime.now(UTC) + timedelta(hours=10),
        )
        on_v3 = a_trader(sess, "on-v3", store, b"his own file\n")
        sess.add(
            m.ConsentEvent(
                trader_id=on_v3.id,
                purpose=s.ConsentPurpose.BROKER_PULL,
                scope="v1",
                terms_version="broker-3-draft",
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="[broker-3-draft] x",
            )
        )
        sess.flush()
        with pytest.raises(bc.NoConsentInForce):
            bc.store_key(
                sess,
                on_v3,
                "fyers",
                secrets.token_urlsafe(32),
                FILE_KEY,
                expires_at=datetime.now(UTC) + timedelta(hours=10),
            )
        kept = sess.scalars(select(m.BrokerConnection.trader_id)).all()
        assert kept == [on_v31.id]
