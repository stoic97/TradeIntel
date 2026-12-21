"""TICKET-1186: the broker key is kept, encrypted, between visits, until he disconnects, deletes
his account, or the broker's own key expires (TICKET-1062's ruling B, comment 17392).

Gate 1 as amended on the ticket (comment 18014): "fetches the trades since the last fetch" is met
by the hook and its test; the live Dhan fetch is the connector's ticket. So the fetch here is a
fake the test hands in, recording what it was asked for.

The consent's version 2 sentences are typed below from the D9 sign-off (comment 18014), not read
back from the module, and compared with the text in force word for word.

Every key is made when the test runs: no key, token or ciphertext is written in the repo.
"""

from __future__ import annotations

import inspect
import re
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from cryptography.fernet import Fernet
from sqlalchemy import select, text
from sqlalchemy.dialects import sqlite

from services.production.accounts import broker_connection as bc
from services.production.accounts import consent as cs
from services.production.accounts import deletion
from services.production.api.routes_consent import _grants_on_an_older_text, consent_state
from services.production.db import models as m
from services.production.db import types as dbtypes
from services.production.db.session import make_engine, make_session, run_migrations
from services.shared.schemas import scope_v1 as s
from tests.unit.accounts.conftest import a_trader

# D9-signed by rikk, 11 Dec 2026 (TICKET-1186, comment 18014), typed here from the comment.
SIGNED_V2 = (
    "To fetch, we keep a connection key for your account between your visits, stored encrypted "
    "and never shown, until you disconnect or Dhan's key expires, whichever comes first. "
    "When Dhan's key expires, we delete our copy and ask you to connect again."
)
# The version 1 sentence it replaces (consent.py on main at 3bdf38c2, lines 184-185).
V1_SENTENCE = (
    "To fetch, we hold a connection key for your account only while a fetch is running, "
    "then it is deleted."
)

# The connection is made now (store_key refuses a key whose expiry is already past); every
# visit after it is an explicit time handed to fetch_on_open.
T0 = datetime.now(UTC).replace(microsecond=0)
DAY = timedelta(hours=24)  # Dhan's web token: "valid for 24 hours" (consent doc, ruling B section)


def _fresh() -> tuple[str, str]:
    return Fernet.generate_key().decode(), secrets.token_urlsafe(32)


def _api(name: str):
    """The module's name, or a failed assertion saying the key is not kept between visits."""
    found = getattr(bc, name, None)
    assert found is not None, f"broker_connection has no {name}: the key is not kept between visits"
    return found


def _store(sess, trader, key: str, file_key: str, *, expires_at: datetime) -> None:
    assert "expires_at" in inspect.signature(bc.store_key).parameters, (
        "store_key keeps no expiry: a kept key could outlive the broker's"
    )
    bc.store_key(sess, trader, "dhan", key, file_key, expires_at=expires_at)


def _trader(sess, store, login_id: str = "visitor", grant: bool = True) -> m.Trader:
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
    if grant:
        bc.grant(sess, trader)
    return trader


def _rows(sess) -> int:
    return sess.execute(text("SELECT count(*) FROM broker_connection")).scalar()


def _keys(sess) -> int:
    """Rows that still hold a key (a lapsed row keeps none)."""
    return sess.execute(
        text("SELECT count(*) FROM broker_connection WHERE token_ciphertext != ''")
    ).scalar()


class FakeFetch:
    """Stands in for the connector's fetch: records the key and the since-point it was given."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, datetime | None]] = []

    def __call__(self, key: str, since: datetime | None) -> None:
        self.calls.append((key, since))


# ---------- gate 1: kept between visits; each visit fetches since the last fetch ----------


def test_the_key_survives_the_end_of_a_visit_and_opens_on_the_next(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        first = FakeFetch()
        _api("fetch_on_open")(sess, trader, "dhan", file_key, first, now=T0 + timedelta(hours=1))
        sess.commit()
        assert _rows(sess) == 1, "the key was deleted when the fetch ended (version 1 behaviour)"
        second = FakeFetch()
        _api("fetch_on_open")(sess, trader, "dhan", file_key, second, now=T0 + timedelta(hours=5))
        assert [k for k, _ in second.calls] == [broker_key]


def test_each_visit_fetches_from_the_last_fetch(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        fetch = FakeFetch()
        visits = [T0 + timedelta(hours=1), T0 + timedelta(hours=3), T0 + timedelta(hours=8)]
        for at in visits:
            _api("fetch_on_open")(sess, trader, "dhan", file_key, fetch, now=at)
            sess.commit()
        # The first visit has no earlier fetch; each later one starts where the one before began.
        assert [since for _, since in fetch.calls] == [None, visits[0], visits[1]]


def test_a_failed_fetch_does_not_move_the_since_point(engine, store):
    file_key, broker_key = _fresh()

    def failing(key, since):
        raise RuntimeError("the broker did not answer")

    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        first = T0 + timedelta(hours=1)
        _api("fetch_on_open")(sess, trader, "dhan", file_key, FakeFetch(), now=first)
        sess.commit()
        with pytest.raises(RuntimeError):
            _api("fetch_on_open")(
                sess, trader, "dhan", file_key, failing, now=T0 + timedelta(hours=2)
            )
        sess.rollback()
        fetch = FakeFetch()
        _api("fetch_on_open")(sess, trader, "dhan", file_key, fetch, now=T0 + timedelta(hours=3))
        assert [since for _, since in fetch.calls] == [first]


def test_no_key_means_no_fetch(engine, store):
    file_key, _ = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        fetch = FakeFetch()
        assert _api("fetch_on_open")(sess, trader, "dhan", file_key, fetch, now=T0) is None
        assert fetch.calls == []


# ---------- gate 2: three deletions, whichever comes first; no row remains ----------


def test_disconnect_deletes_the_kept_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        _api("fetch_on_open")(sess, trader, "dhan", file_key, FakeFetch(), now=T0)
        sess.commit()
        bc.disconnect(sess, trader, "dhan")
        sess.commit()
        assert _rows(sess) == 0
        fetch = FakeFetch()
        assert _api("fetch_on_open")(sess, trader, "dhan", file_key, fetch, now=T0) is None
        assert fetch.calls == []


def test_account_deletion_deletes_the_kept_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        trader_id = trader.id
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        _api("fetch_on_open")(sess, trader, "dhan", file_key, FakeFetch(), now=T0)
        sess.commit()
        deletion.delete_trader(sess, store, trader=trader)
        sess.commit()
        assert _rows(sess) == 0
        assert deletion.nothing_remains(sess, store, trader_id) == []


@pytest.mark.parametrize("after", [timedelta(0), timedelta(seconds=1), timedelta(days=3)])
def test_expiry_deletes_the_copy_and_asks_him_to_connect_again(engine, store, after):
    """Sentence 2 of the signed text, pinned at the answer the connector's page will read."""
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        fetch = FakeFetch()
        visit = _api("fetch_on_open")(sess, trader, "dhan", file_key, fetch, now=T0 + DAY + after)
        sess.commit()
        assert visit is not None and visit.reconnect is True
        assert fetch.calls == [], "an expired key was used"
        # Changed by hand for TICKET-1337: the copy of the key is deleted as before; the row stays
        # with no key, only so the accounts list can say which account needs reconnecting.
        assert _keys(sess) == 0
        assert not bc.is_connected(sess, trader)
        assert bc.key_for_fetch(sess, trader, "dhan", file_key) is None


def test_a_key_still_alive_one_second_before_expiry_is_used(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        fetch = FakeFetch()
        visit = _api("fetch_on_open")(
            sess, trader, "dhan", file_key, fetch, now=T0 + DAY - timedelta(seconds=1)
        )
        assert visit is not None and visit.reconnect is False
        assert [k for k, _ in fetch.calls] == [broker_key]
        assert _rows(sess) == 1


def test_a_key_the_broker_says_is_already_expired_is_not_kept(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        with pytest.raises(ValueError) as caught:
            _store(
                sess,
                trader,
                broker_key,
                file_key,
                expires_at=datetime.now(UTC) - timedelta(minutes=1),
            )
        assert broker_key not in str(caught.value)
        assert _rows(sess) == 0


def test_every_kept_key_carries_its_expiry(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        assert "expires_at" in inspect.signature(bc.store_key).parameters, (
            "store_key keeps no expiry"
        )
        with pytest.raises(TypeError):
            bc.store_key(sess, trader, "dhan", broker_key, file_key)  # no expires_at
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        row = sess.scalars(select(m.BrokerConnection)).one()
        assert row.key_expires_at == T0 + DAY
        assert row.last_fetched_at is None


# ---------- negative space: the answers never carry the key ----------


def test_the_expired_answer_and_the_visit_never_show_the_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        live = _api("fetch_on_open")(sess, trader, "dhan", file_key, FakeFetch(), now=T0)
        assert broker_key not in repr(live) and broker_key not in str(live)
        expired = _api("fetch_on_open")(
            sess, trader, "dhan", file_key, FakeFetch(), now=T0 + 2 * DAY
        )
        assert expired.key is None
        assert broker_key not in repr(expired)


# ---------- gate 4: consent version 2, and a trader on version 1 sees it first ----------


# Changed by hand for TICKET-1275: version 3 is now in force and names three brokers, so these
# pins read version 2 as it was shown (cs.BROKER_PULL_V2). Version 3's words are pinned in
# test_broker_consent_names_each_broker.py.
def test_version_2_says_what_ruling_b_does_in_the_signed_words():
    assert cs.BROKER_PULL_V2.version == "broker-2-draft"
    assert (
        cs.BROKER_PULL_V2.reviewed is False
    )  # stays a draft until the rejection test (16 Nov ruling)
    assert SIGNED_V2 in cs.BROKER_PULL_V2.what_we_fetch
    words = cs.broker_pull_wording(cs.BROKER_PULL_V2)
    assert SIGNED_V2 in words
    assert V1_SENTENCE not in words
    assert "only while a fetch is running" not in words


def test_the_signed_words_match_token_by_token():
    """Rule 17: the artifact compared with the signed source, so a retyped comma shows up here."""
    tokens = re.findall(r"\w+|[^\w\s]", SIGNED_V2)
    start = cs.BROKER_PULL_V2.what_we_fetch.index("To fetch,")
    shipped = re.findall(r"\w+|[^\w\s]", cs.BROKER_PULL_V2.what_we_fetch[start:])
    assert shipped == tokens


def test_the_rest_of_version_1_is_unchanged():
    text = cs.BROKER_PULL_V2
    assert text.what_we_fetch.startswith(
        "Your trades from Dhan, the good months and the bad ones alike. Dhan is an "
        "outside service, and this connection is the one place this product talks to it. "
    )
    assert (
        text.how_often
        == "When you open Scope, we fetch the trades you've made since the last time."
    )
    assert text.how_to_stop == (
        "Press Disconnect in your settings. Anything held is deleted at once "
        "and nothing more is fetched."
    )


def test_a_grant_on_version_1_cannot_keep_a_key_and_is_asked_again(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store, grant=False)
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.BROKER_PULL,
                scope="v1",
                terms_version="broker-1-draft",
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="[broker-1-draft] x",
            )
        )
        sess.commit()
        assert _grants_on_an_older_text(sess, trader) == {s.ConsentPurpose.BROKER_PULL}
        assert consent_state(sess, trader)[s.ConsentPurpose.BROKER_PULL] is False
        with pytest.raises(_api("NoConsentInForce")) as caught:
            _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        assert broker_key not in str(caught.value)
        assert _rows(sess) == 0
        # Once he agrees to version 2, the key is kept.
        bc.grant(sess, trader)
        _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)
        sess.commit()
        assert _rows(sess) == 1


def test_a_withdrawn_grant_cannot_keep_a_key(engine, store):
    file_key, broker_key = _fresh()
    with make_session(engine) as sess:
        trader = _trader(sess, store)
        bc.disconnect(sess, trader, "dhan")
        with pytest.raises(_api("NoConsentInForce")):
            _store(sess, trader, broker_key, file_key, expires_at=T0 + DAY)


# ---------- the migration: two columns on the table 0017 made; no live import (R2) ----------

MIGRATION = Path("migrations/versions/0028_broker_key_kept.py")


def test_the_migration_does_not_import_the_live_code():
    assert MIGRATION.exists(), f"no {MIGRATION}"
    body = re.sub(r'^"""[\s\S]*?"""', "", MIGRATION.read_text(encoding="utf-8"), count=1)
    assert "services" not in body, "0028 must carry the column type as a frozen snapshot"


def test_the_snapshot_type_is_the_live_type_today():
    """0028 writes sa.DateTime() where the model has AwareDateTime: the same column in SQLite."""
    dialect = sqlite.dialect()
    assert sa.DateTime().compile(dialect=dialect) == dbtypes.AwareDateTime().compile(
        dialect=dialect
    )


def test_the_migration_adds_the_columns_and_the_key_stays_not_null(tmp_path):
    assert MIGRATION.exists(), f"no {MIGRATION}"
    engine = make_engine(f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    run_migrations(engine, "0028")
    columns = {c["name"]: c for c in sa.inspect(engine).get_columns("broker_connection")}
    assert columns["token_ciphertext"]["nullable"] is False
    assert columns["key_expires_at"]["nullable"] is False
    assert columns["last_fetched_at"]["nullable"] is True
    engine.dispose()


def test_the_migration_runs_whatever_the_live_type_becomes(tmp_path, monkeypatch):
    """If AwareDateTime later changes, 0028 still builds the same table: it never reads it."""
    assert MIGRATION.exists(), f"no {MIGRATION}"
    engine = make_engine(f"sqlite:///{(tmp_path / 'later.db').as_posix()}")
    run_migrations(engine, "0027")  # the earlier migrations still import it; 0028 must not
    monkeypatch.setattr(dbtypes, "AwareDateTime", None)
    run_migrations(engine, "0028")
    assert "key_expires_at" in {
        c["name"] for c in sa.inspect(engine).get_columns("broker_connection")
    }
    engine.dispose()


def test_a_row_left_from_version_1_is_not_carried_into_version_2(tmp_path):
    """Version 1 promised the key was gone when its fetch ended, so no row can carry over."""
    assert MIGRATION.exists(), f"no {MIGRATION}"
    engine = make_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    run_migrations(engine, "0027")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO trader (login_id, display_name, password_hash, created_at, "
                "development_data) VALUES ('old', 'old', 'x', '2026-12-01 00:00:00', 1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO broker_connection (trader_id, broker, token_ciphertext, connected_at) "
                "VALUES (1, 'dhan', 'x', '2026-12-01 00:00:00')"
            )
        )
    run_migrations(engine, "0028")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM broker_connection")).scalar() == 0
    engine.dispose()
