"""TICKET-1061: the broker key is really stored encrypted, and opened only for the fetch.

The consent text (TICKET-896) says "It is stored encrypted and never shown". Until this
ticket that was a column name. Now ``store_key`` writes Fernet ciphertext under the file key
(``SCOPE_FILE_KEY``, as the file store and the market token use) and ``key_for_fetch`` is the
one place it is opened.

Every key here is made when the test runs: no key, token or ciphertext is written in the repo.
The plain key is checked against the stored column with Fernet itself, not with the module's
own reader, so the proof does not lean on the code it proves.
"""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import deletion
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.unit.accounts.conftest import a_trader

REPO = Path(__file__).resolve().parents[3]
# The broker's expiry for a key stored here; TICKET-1186 made it required.
LATER = datetime.now(UTC) + timedelta(days=1)


def _api(name: str):
    """The module's function, or a failed assertion saying the key is never encrypted."""
    fn = getattr(bc, name, None)
    assert fn is not None, f"broker_connection has no {name}(): nothing encrypts the broker key"
    return fn


def _fresh() -> tuple[str, str]:
    """A file key and a broker key, both made now."""
    return Fernet.generate_key().decode(), secrets.token_urlsafe(32)


def _trader(sess, store, login_id: str = "keyholder") -> m.Trader:
    trader = a_trader(sess, login_id, store, b"his own file\n")
    trader.development_data = True
    sess.add(
        m.ConsentEvent(
            trader_id=trader.id,
            purpose=s.ConsentPurpose.DIAGNOSIS,
            scope="v1",
            terms_version=cs.CURRENT.version,
            granted=True,
            at=datetime.now(UTC),
            method="web",
            wording_shown="x" * 100,
        )
    )
    sess.flush()
    bc.grant(sess, trader)
    return trader


def _stored_column(sess) -> list[str]:
    return list(sess.execute(text("SELECT token_ciphertext FROM broker_connection")).scalars())


# Gate 1, first test: the stored column does not hold the key's text.
def test_the_stored_column_never_holds_the_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _api("store_key")(sess, trader, "dhan", broker_key, file_key, expires_at=LATER)
        sess.commit()

        stored = _stored_column(sess)
        assert len(stored) == 1
        assert broker_key not in stored[0]
        # Independent check: it is Fernet under the file key, opened here without the module.
        assert Fernet(file_key.encode()).decrypt(stored[0].encode()).decode() == broker_key


# Gate 1, second test: the fetch path gets the original key back.
def test_the_fetch_path_gets_the_original_key_back(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _api("store_key")(sess, trader, "dhan", broker_key, file_key, expires_at=LATER)
        sess.commit()
        assert _api("key_for_fetch")(sess, trader, "dhan", file_key) == broker_key


def test_storing_again_replaces_the_one_row(engine, store):
    file_key, first = _fresh()
    second = secrets.token_urlsafe(32)
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _api("store_key")(sess, trader, "dhan", first, file_key, expires_at=LATER)
        _api("store_key")(sess, trader, "dhan", second, file_key, expires_at=LATER)
        sess.commit()
        assert len(_stored_column(sess)) == 1
        assert _api("key_for_fetch")(sess, trader, "dhan", file_key) == second


def test_a_wrong_file_key_opens_nothing(engine, store):
    file_key, broker_key = _fresh()
    other_key = Fernet.generate_key().decode()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _api("store_key")(sess, trader, "dhan", broker_key, file_key, expires_at=LATER)
        sess.commit()
        assert _api("key_for_fetch")(sess, trader, "dhan", other_key) is None


def test_no_row_means_no_key(engine, store):
    file_key, _ = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        assert _api("key_for_fetch")(sess, trader, "dhan", file_key) is None


def test_a_plain_value_already_in_the_column_is_refused_not_used(engine, store):
    """A row written before this ticket would hold the key as it came. It is not handed out."""
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        sess.add(
            m.BrokerConnection(
                trader_id=trader.id,
                broker="dhan",
                token_ciphertext=broker_key,
                connected_at=datetime.now(UTC),
                key_expires_at=LATER,
            )
        )
        sess.commit()
        assert _api("key_for_fetch")(sess, trader, "dhan", file_key) is None


# Negative space: where the key must never appear.
def test_an_error_while_storing_never_carries_the_key(engine, store):
    _, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        store_key = _api("store_key")
        with pytest.raises(ValueError) as caught:
            store_key(sess, trader, "dhan", broker_key, "not-a-fernet-key", expires_at=LATER)
        assert broker_key not in str(caught.value)
        assert broker_key not in repr(caught.value)
        assert _stored_column(sess) == []


def test_the_withdrawal_row_never_carries_the_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _api("store_key")(sess, trader, "dhan", broker_key, file_key, expires_at=LATER)
        sess.commit()
        ciphertext = _stored_column(sess)[0]

        bc.disconnect(sess, trader, "dhan")
        sess.commit()

        ledger = sess.scalars(
            select(m.ConsentEvent.wording_shown).where(m.ConsentEvent.trader_id == trader.id)
        ).all()
        for words in ledger:
            assert broker_key not in words
            assert ciphertext not in words


# Gate 3: disconnect and /delete still leave no row, with a key stored the new way.
def test_disconnect_leaves_no_row(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _api("store_key")(sess, trader, "dhan", broker_key, file_key, expires_at=LATER)
        sess.commit()
        bc.disconnect(sess, trader, "dhan")
        sess.commit()
        assert _stored_column(sess) == []
        assert _api("key_for_fetch")(sess, trader, "dhan", file_key) is None


def test_deletion_leaves_no_row_and_its_record_never_carries_the_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        trader_id = trader.id
        _api("store_key")(sess, trader, "dhan", broker_key, file_key, expires_at=LATER)
        sess.commit()
        ciphertext = _stored_column(sess)[0]

        record = deletion.delete_trader(sess, store, trader=trader)
        sess.commit()

        assert _stored_column(sess) == []
        assert deletion.nothing_remains(sess, store, trader_id) == []
        assert json.loads(record.what_removed)["rows"]["broker_connection"] == 1
        kept = f"{record.what_removed} {record.what_retained} {record.locations_checked}"
        assert broker_key not in kept
        assert ciphertext not in kept


def test_only_the_broker_connection_module_touches_the_column():
    """Decrypted only for the fetch: no other production module reads or writes the column."""
    allowed = {
        "services/production/accounts/broker_connection.py",
        "services/production/db/models.py",
    }
    touching = {
        p.relative_to(REPO).as_posix()
        for p in (REPO / "services").rglob("*.py")
        if "token_ciphertext" in p.read_text(encoding="utf-8")
    }
    assert touching <= allowed, touching - allowed
    source = (REPO / "services/production/accounts/broker_connection.py").read_text(
        encoding="utf-8"
    )
    assert source.count(".decrypt(") == 1


# Gate 4: the consent text stays a draft. Version 2 since TICKET-1186 (ruling B, D9-signed on
# that ticket), version 3 since TICKET-1275 (names Dhan, Zerodha and Upstox); still unreviewed
# until each broker's check has passed (16 Nov ruling).
# Changed by hand for 1342: consent version 3.1 (version 3 with Fyers named) is in force and
# reviewed under the founders' switch-on ruling of 20 Dec 2026 (epic 1269, comment 18773). Version 3
# is kept as it was shown, as cs.BROKER_PULL_V3, reviewed as well (rikk, as founder, 20 Dec 2026).
def test_the_broker_text_is_version_3_1_and_reviewed():
    assert cs.BROKER_PULL.version == "broker-3.1"
    assert cs.BROKER_PULL.reviewed is True
    assert cs.BROKER_PULL_V3.version == "broker-3-draft"
    assert cs.BROKER_PULL_V3.reviewed is True
