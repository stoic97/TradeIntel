"""The three said-after answers through the route, and their
counts on the rendered Your Journals page.

Gate 4: each of the three answers (``exit_how``, ``target``, ``planned``) is posted from the
card and then changed, through ``POST /journals/{id}/field``; a value off the list answers 400;
another trader's trade id answers 404.

Gate 5: the rate ("made money R of 100") and "too few to say" are read off the rendered page,
not the view dict.

Every trade is the made-up contract fixture (tests/fixtures/mirror_contract/main.json). The
expected lines are worked by hand below. The rate case uses no level trade; a level trade is pinned in
test_said_after_one_rule.py.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import fields as fl
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import journals_client, journals_engine
from tests.helpers.said_after_block import said_after_block

CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


@pytest.fixture()
def engine():
    return journals_engine()


@pytest.fixture()
def client(engine):
    return journals_client(engine)


def _day(engine) -> m.Journal:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Journal).where(m.Journal.period_start == "2026-09-01")).first()


def _cards(client, journal: m.Journal) -> str:
    """The day page with its trade cards; a day not worth a look asks "Do you remember this
    day?" first (906), and he says yes."""
    page = client.get(f"/journals/{journal.id}").text
    if "Do you remember this day?" in page:
        token = CSRF.search(page).group(1)
        client.post(f"/journals/{journal.id}/remember", data={"answer": "yes", "csrf_token": token})
        page = client.get(f"/journals/{journal.id}").text
    return page


def _post(client, journal_id: int, token: str, trip_id: str, **answer):
    return client.post(
        f"/journals/{journal_id}/field",
        data={"csrf_token": token, "trip_id": trip_id, **answer},
        follow_redirects=False,
    )


def _text(html: str) -> str:
    """The page as read: tags out, whitespace as one space, none before a comma or stop (a
    closing </span> is not a space on the page)."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    return re.sub(r" ([,.])", r"\1", text)


# ---------- gate 4: post, then change, each of the three ----------


@pytest.mark.parametrize(
    "field, first, second",
    [
        ("exit_how", "closed", "stop"),
        ("target", "price", "none"),
        ("planned", "yes", "no"),
    ],
)
def test_each_answer_is_posted_from_the_card_and_changed(engine, client, field, first, second):
    journal = _day(engine)
    page = _cards(client, journal)
    token = CSRF.search(page).group(1)

    assert _post(client, journal.id, token, "t02", **{field: first}).status_code == 303
    assert _post(client, journal.id, token, "t02", **{field: second}).status_code == 303

    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.JournalFieldEntry)
            .where(m.JournalFieldEntry.field == field, m.JournalFieldEntry.trip_id == "t02")
            .order_by(m.JournalFieldEntry.id)
        ).all()
        assert [r.value for r in rows] == [first, second]
        assert rows[0].previous_entry_id is None
        assert rows[1].previous_entry_id == rows[0].id
        assert {r.capture_phase for r in rows} == {s.CapturePhase.AFTER_CLOSE}

    # TICKET-1151: a day asks three questions at most (journal/taps.py). The answer as it stands
    # shows on t02's row of the day's timeline, as "You: {answer}" (TICKET-1390: a counted
    # answer, so it may stand beside the trade's result), once the taps are answered or skipped.
    page = client.get(f"/journals/{journal.id}?then=day").text
    said = _text(page.split('id="trade-t02"', 1)[1].split("</li>", 1)[0])
    labels = dict(fl.CHOICES[field])
    assert f"You: {labels[second]}" in said
    assert f"You: {labels[first]}" not in said


@pytest.mark.parametrize("field", ["exit_how", "target", "planned"])
def test_a_value_off_the_list_answers_400_and_stores_nothing(engine, client, field):
    journal = _day(engine)
    token = CSRF.search(_cards(client, journal)).group(1)
    assert _post(client, journal.id, token, "t02", **{field: "maybe"}).status_code == 400
    with make_session(engine) as sess:
        assert (
            sess.scalars(
                select(m.JournalFieldEntry).where(m.JournalFieldEntry.field == field)
            ).all()
            == []
        )


def _another_trader_with_a_trade(engine, trip_id: str) -> None:
    """A second trader whose one trade has an id the signed-in trader does not have."""
    at = datetime(2026, 9, 1, 4, 0, tzinfo=UTC)
    with make_session(engine) as sess:
        other = m.Trader(
            display_name="Other",
            login_id="other",
            password_hash="x",
            created_at=datetime.now(UTC),
            development_data=True,
        )
        sess.add(other)
        sess.flush()
        raw = m.RawFile(
            trader_id=other.id,
            sha256="e" * 64,
            original_name="o.csv",
            size=1,
            stored_path="/tmp/o",
            uploaded_at=datetime.now(UTC),
        )
        sess.add(raw)
        sess.flush()
        imp = m.Import(
            trader_id=other.id,
            raw_file_id=raw.id,
            source_account="B",
            adapter_id="dhan_tradebook_v1",
            adapter_version="1",
            filemap_version="1",
            code_version="fixturesha",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=1,
            rows_parsed=1,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=1,
            density_default_unit="day",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        sess.add(
            m.Trip(
                import_id=imp.id,
                trip_id=trip_id,
                trading_day="2026-09-01",
                exchange="NSE",
                symbol="WIDGET",
                segment="OPT",
                direction="LONG",
                entry_ts=at,
                exit_ts=at,
                quantity=1,
                entry_price=Decimal(100),
                exit_price=Decimal(100),
                gross=Decimal(0),
                fees=Decimal(0),
                net=Decimal(0),
                fees_available=False,
                risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
            )
        )
        sess.commit()


@pytest.mark.parametrize(
    "field, value", [("exit_how", "closed"), ("target", "price"), ("planned", "yes")]
)
def test_another_traders_trade_answers_404_and_stores_nothing(engine, client, field, value):
    _another_trader_with_a_trade(engine, "not-his")
    journal = _day(engine)
    token = CSRF.search(_cards(client, journal)).group(1)
    assert _post(client, journal.id, token, "not-his", **{field: value}).status_code == 404
    with make_session(engine) as sess:
        assert (
            sess.scalars(
                select(m.JournalFieldEntry).where(m.JournalFieldEntry.trip_id == "not-his")
            ).all()
            == []
        )


# ---------- gate 5: the rate and "too few to say" on the rendered page ----------

# Worked by hand from main.json (no level trade in either group; t11 and t13 are left out):
#   "No"  on t01 t02 t03 t14..t40 = 30 trades. Made money: t01 t16 t27 t31 t35 = 5; lost 25.
#         5 / 30 = 16.7 of 100, said as "17 of 100".
#   "Yes" on t04..t10 = 7 trades. Made money: t07; lost 6. Under 30: too few to say.
#   Answered for 37 of 40 trades.
NOT_PLANNED = ["t01", "t02", "t03", *(f"t{i:02d}" for i in range(14, 41))]
PLANNED = [f"t{i:02d}" for i in range(4, 11)]


def test_the_rate_and_too_few_to_say_are_on_the_rendered_page(engine, client):
    assert len(NOT_PLANNED) == 30 and len(PLANNED) == 7
    journal = _day(engine)
    token = CSRF.search(_cards(client, journal)).group(1)
    for tid in NOT_PLANNED:
        assert _post(client, journal.id, token, tid, planned="no").status_code == 303
    for tid in PLANNED:
        assert _post(client, journal.id, token, tid, planned="yes").status_code == 303

    text = _text(said_after_block(engine))
    planned = text[text.index(fl.QUESTIONS["planned"]) :]
    assert planned.startswith(
        "Planned before the session? Answered for 37 of 40 trades, said after the trade."
    ), planned[:120]
    assert (
        "No: 30 trades, 25 of them losses, made money 17 of 100, said after the trade."
    ) in planned, planned[:400]
    assert (
        "Yes: 7 trades, 6 of them losses, made money too few to say, said after the trade."
    ) in planned, planned[:400]
