"""TICKET-1209: after "Delete everything" the record that he consented is kept, as promised.

Both pages say two rows are kept: that this account agreed, and that it asked to be deleted
and was. Until this ticket only the second survived; the consent rows went with everything
else. Ruled (option a): keep a minimal record of each consent he gave, its version and when,
tied to the deletion record by its id. No account id, no name, no file, no trade, no figure.

Synthetic rows only.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import inspect, select

from services.production.accounts import deletion
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.unit.accounts.conftest import a_trader

KEPT_TABLE = "deletion_consent_kept"
KEPT_COLUMNS = {"id", "deletion_record_id", "terms_version", "given_at"}
"""All the kept consent row says: which version he agreed to, when, and which deletion."""

GIVEN = datetime(2026, 9, 1, 9, 15, tzinfo=UTC)
PULL_GIVEN = datetime(2026, 9, 3, 18, 40, tzinfo=UTC)
WITHDRAWN = datetime(2026, 9, 5, 8, 0, tzinfo=UTC)


def _with_consents(sess, store, login_id: str) -> m.Trader:
    """A trader whose ledger holds two consents given and one withdrawn, at known times."""
    trader = a_trader(sess, login_id, store, f"{login_id}'s own file\n".encode())
    sess.execute(m.ConsentEvent.__table__.delete().where(m.ConsentEvent.trader_id == trader.id))
    for purpose, version, granted, at in (
        (s.ConsentPurpose.DIAGNOSIS, "1", True, GIVEN),
        (s.ConsentPurpose.BROKER_PULL, "2", True, PULL_GIVEN),
        (s.ConsentPurpose.BROKER_PULL, "2", False, WITHDRAWN),
    ):
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=purpose,
                scope="v1",
                terms_version=version,
                granted=granted,
                at=at,
                method="web",
                wording_shown="the words he was shown",
            )
        )
    sess.commit()
    return trader


def _kept(sess) -> list[tuple[int, str, datetime]]:
    return [
        tuple(r)
        for r in sess.execute(
            select(
                m.DeletionConsentKept.deletion_record_id,
                m.DeletionConsentKept.terms_version,
                m.DeletionConsentKept.given_at,
            ).order_by(m.DeletionConsentKept.given_at)
        ).all()
    ]


def test_each_consent_he_gave_is_kept_with_its_version_and_time(engine, store):
    with make_session(engine) as sess:
        trader = _with_consents(sess, store, "rikk")
        trader_id = trader.id
        record = deletion.delete_trader(sess, store, trader=trader)
        sess.commit()

        assert _kept(sess) == [(record.id, "1", GIVEN), (record.id, "2", PULL_GIVEN)]
        # His consent ledger itself is gone: the wording, the purpose, his account id.
        assert deletion.nothing_remains(sess, store, trader_id) == []
        assert sess.scalars(select(m.DeletionRecord)).one().id == record.id


def test_the_kept_consent_row_holds_nothing_personal(engine):
    columns = {c["name"] for c in inspect(engine).get_columns(KEPT_TABLE)}
    assert columns == KEPT_COLUMNS
    (fk,) = inspect(engine).get_foreign_keys(KEPT_TABLE)
    assert fk["referred_table"] == "deletion_record"
    assert fk["constrained_columns"] == ["deletion_record_id"]


def test_another_accounts_consents_are_not_kept_for_him(engine, store):
    with make_session(engine) as sess:
        first = _with_consents(sess, store, "one")
        second = _with_consents(sess, store, "two")
        second_id = second.id
        record = deletion.delete_trader(sess, store, trader=first)
        sess.commit()

        assert {row[0] for row in _kept(sess)} == {record.id}
        assert len(_kept(sess)) == 2
        assert (
            len(
                sess.scalars(
                    select(m.ConsentEvent.id).where(m.ConsentEvent.trader_id == second_id)
                ).all()
            )
            == 3
        )


def test_a_rolled_back_delete_keeps_his_consents_and_writes_nothing(engine, store):
    with make_session(engine) as sess:
        trader = _with_consents(sess, store, "rikk")
        trader_id = trader.id
        deletion.delete_trader(sess, store, trader=trader)
        sess.rollback()

        assert (
            len(
                sess.scalars(
                    select(m.ConsentEvent.id).where(m.ConsentEvent.trader_id == trader_id)
                ).all()
            )
            == 3
        )
        assert _kept(sess) == []
        assert sess.scalars(select(m.DeletionRecord.id)).all() == []
        assert sess.get(m.Trader, trader_id) is not None
