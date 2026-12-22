"""TICKET-896: consent for a recurring, read-only broker pull.

A trader who uploads a file agrees to one diagnosis of that file. A broker connection
is a standing permission to fetch his trades, so it is its own consent: its own words,
its own ledger kind (``broker_pull``), its own version, and never an amendment to the
diagnosis consent. Disconnecting is one action: the stored key is deleted and nothing
more is fetched, and every report he already has stays. Deleting his account removes
the key with everything else.
"""

from __future__ import annotations

import dataclasses
import json
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import func, select

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import deletion
from services.production.api.routes_consent import _grants_on_an_older_text, consent_state
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.unit.accounts.conftest import a_trader

# Made when the tests run: no key or ciphertext is written in the repo (TICKET-1061).
FILE_KEY = Fernet.generate_key().decode()
KEY = secrets.token_urlsafe(32)


def connected(sess, store, login_id: str = "connected") -> m.Trader:
    """A development account with a current diagnosis grant, a broker grant and a key."""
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
    bc.store_key(
        sess, trader, "dhan", KEY, FILE_KEY, expires_at=datetime.now(UTC) + timedelta(days=1)
    )
    return trader


def broker_rows(sess, trader_id: int) -> list[m.ConsentEvent]:
    return list(
        sess.scalars(
            select(m.ConsentEvent)
            .where(
                m.ConsentEvent.trader_id == trader_id,
                m.ConsentEvent.purpose == s.ConsentPurpose.BROKER_PULL,
            )
            .order_by(m.ConsentEvent.id)
        ).all()
    )


def test_broker_pull_is_its_own_kind_and_not_in_the_diagnosis_text():
    assert s.ConsentPurpose.BROKER_PULL.value == "broker_pull"
    assert cs.BROKER_PULL.purpose.enum is s.ConsentPurpose.BROKER_PULL
    assert "broker_pull" not in {p.key for p in cs.CURRENT.purposes}
    assert cs.CURRENT.version == "2"  # Google and the recovery email named, 22 Dec 2026
    assert cs.BROKER_PULL.version != cs.CURRENT.version


def test_the_words_say_what_how_often_read_only_how_long_and_how_to_stop():
    words = cs.broker_pull_wording()
    text = cs.BROKER_PULL
    assert cs.READ_ONLY_PROMISE == (
        "Read-only: we fetch your trades and nothing else. Scope never places, changes or "
        "cancels an order. Dhan would only accept an order made with this key from an "
        "address you register with Dhan yourself, and nothing in Scope asks you to."
    )
    assert cs.READ_ONLY_PROMISE in words
    for part in (text.what_we_fetch, text.how_often, text.how_to_stop, text.what_stopping_keeps):
        assert part and part in words
    assert words.startswith(f"[{text.version}]")


def test_retention_is_the_existing_wording_not_a_new_period():
    assert cs.BROKER_PULL.how_long == cs.CURRENT.how_long
    words = cs.broker_pull_wording()
    assert cs.CURRENT.how_long in words
    assert cs.CURRENT.what_deletion_covers in words


# Changed by hand for 1342: the version in force (3.1) is reviewed under the founders' switch-on
# ruling of 20 Dec 2026 (epic 1269, comment 18773). The rule for a draft still holds, so it is
# checked on a draft copy of the same text.
def test_a_draft_is_refused_to_a_real_account_and_the_version_in_force_is_reviewed():
    draft = dataclasses.replace(cs.BROKER_PULL, reviewed=False)
    with pytest.raises(cs.UnreviewedConsentText):
        cs.require_reviewed(draft, development_data=False)
    cs.require_reviewed(draft, development_data=True)
    assert cs.BROKER_PULL.reviewed is True
    cs.require_reviewed(cs.BROKER_PULL, development_data=False)


@pytest.mark.parametrize(
    "never", ["guaranteed", "platform", "signal", "you should", "we recommend", "profitable"]
)
def test_the_words_make_no_claim(never):
    assert never not in cs.broker_pull_wording().lower()


def test_a_real_account_cannot_grant_on_a_draft(engine, store, monkeypatch):
    # Changed by hand for 1342 (18773): the version in force is reviewed; a draft is still refused.
    monkeypatch.setattr(cs, "BROKER_PULL", dataclasses.replace(cs.BROKER_PULL, reviewed=False))
    with make_session(engine) as sess:
        trader = a_trader(sess, "real", store, b"his own file\n")
        with pytest.raises(cs.UnreviewedConsentText):
            bc.grant(sess, trader)


# Changed by hand for the founder's ruling of 20 Dec 2026 (epic 1269, comment 18773): consent
# version 3 is reviewed, so a real account may grant it.
def test_a_real_account_can_grant_on_version_3(engine, store):
    with make_session(engine) as sess:
        trader = a_trader(sess, "real", store, b"his own file\n")
        assert trader.development_data is False
        bc.grant(sess, trader)
        sess.commit()
        rows = broker_rows(sess, trader.id)
        assert [(r.granted, r.terms_version) for r in rows] == [(True, cs.BROKER_PULL.version)]


def test_a_grant_is_a_new_row_and_the_diagnosis_consent_is_untouched(engine, store):
    with make_session(engine) as sess:
        trader = connected(sess, store)
        sess.commit()
        rows = broker_rows(sess, trader.id)
        assert [(r.granted, r.terms_version) for r in rows] == [(True, cs.BROKER_PULL.version)]
        assert rows[0].wording_shown == cs.broker_pull_wording()
        state = consent_state(sess, trader)
        assert state[s.ConsentPurpose.DIAGNOSIS] is True
        assert state[s.ConsentPurpose.BROKER_PULL] is True
        assert _grants_on_an_older_text(sess, trader) == set()


def test_disconnect_is_one_action_and_his_reports_stay(engine, store):
    with make_session(engine) as sess:
        trader = connected(sess, store)
        sess.commit()
        imports = sess.scalar(select(func.count()).select_from(m.Import))
        journals = sess.scalar(select(func.count()).select_from(m.Journal))

        bc.disconnect(sess, trader, "dhan")
        sess.commit()

        assert not bc.is_connected(sess, trader)
        assert sess.scalars(select(m.BrokerConnection)).all() == []
        assert [r.granted for r in broker_rows(sess, trader.id)] == [True, False]
        assert consent_state(sess, trader)[s.ConsentPurpose.DIAGNOSIS] is True
        assert sess.scalar(select(func.count()).select_from(m.Import)) == imports
        assert sess.scalar(select(func.count()).select_from(m.Journal)) == journals


def test_deleting_a_connected_trader_leaves_no_key_behind(engine, store):
    with make_session(engine) as sess:
        trader = connected(sess, store)
        trader_id = trader.id
        sess.commit()
        assert "broker_connection" in deletion.nothing_remains(sess, store, trader_id)

        record = deletion.delete_trader(sess, store, trader=trader)
        sess.commit()

        assert sess.scalars(select(m.BrokerConnection)).all() == []
        assert deletion.nothing_remains(sess, store, trader_id) == []
        assert json.loads(record.what_removed)["rows"]["broker_connection"] == 1
        assert sess.scalars(select(m.DeletionRecord)).one().id == record.id
        kept = f"{record.what_removed} {record.what_retained} {record.locations_checked}"
    assert KEY not in kept


def test_how_often_is_when_he_opens_scope_not_a_schedule():
    assert cs.BROKER_PULL.how_often == (
        "When you open Scope, we fetch the trades you've made since the last time."
    )
    words = cs.broker_pull_wording().lower()
    for scheduled in ("trading day", "every day", "again and again"):
        assert scheduled not in words, scheduled


def test_the_key_is_kept_until_he_disconnects_or_the_brokers_key_expires():
    """Changed by hand for TICKET-1186: version 1 kept the key only while a fetch ran; ruling B
    (TICKET-1062) keeps it between visits. The signed sentences are pinned word for word in
    test_broker_key_kept_between_visits.py. Changed by hand for TICKET-1275: version 3 names
    three brokers, so the sentence says "your broker's key" where version 2 said "Dhan's key"."""
    words = cs.broker_pull_wording()
    assert "only while a fetch is running" not in words
    assert "until you disconnect or your broker's key expires" in cs.BROKER_PULL.what_we_fetch
    assert "delete our copy" in cs.BROKER_PULL.what_we_fetch
