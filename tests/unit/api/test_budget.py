"""The risk budget declaration (PRD 5.5, TD-028).

> "How much are you willing to lose on a single trade?" rupees or % of capital
> "Has that been your number for the whole history you uploaded? If it changed,
>  from when?"

The second question is the one most products would skip, and it is the one that
makes the first answer usable: a budget without an effective date tells you nothing
about the trades it is supposed to divide.

Three rules with teeth. A percentage without the capital amount is refused, because
a percentage of nothing has no rupee value and every trip measured against it would
be silently wrong. Declarations are never edited - a new number is a new row, and
October's trips keep October's. And a declaration effective before it was declared
is RETROSPECTIVE, recorded as such, because a number remembered is not a number
committed to.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api.app import create_app
from services.production.api.routes_budget import _today
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations

CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


@pytest.fixture()
def engine():
    import os

    e = make_engine(os.environ["SCOPE_DB"])
    run_migrations(e)
    return e


@pytest.fixture()
def client(engine):
    from services.production.accounts import auth
    from services.shared.schemas import scope_v1 as s

    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="F",
            login_id="fx",
            password_hash=auth.hash_password("a-long-enough-password"),
            created_at=datetime.now(UTC),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.DIAGNOSIS,
                scope="v1",
                terms_version=CONSENT_TEXT.version,
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="x" * 100,
            )
        )
        sess.commit()
    c = TestClient(create_app())
    csrf = CSRF.search(c.get("/login").text).group(1)
    c.post(
        "/login",
        data={"login_id": "fx", "password": "a-long-enough-password", "csrf_token": csrf},
        follow_redirects=False,
    )
    return c


def token(client, path="/budget"):
    return CSRF.search(client.get(path).text).group(1)


def test_the_form_asks_both_questions(client):
    body = client.get("/budget").text.lower()
    assert "willing to lose on a single trade" in body
    assert "whole history" in body or "if it changed" in body


def test_a_rupee_declaration_is_stored(client, engine):
    client.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-09-01",
            "csrf_token": token(client),
        },
    )
    with make_session(engine) as sess:
        stored = sess.scalars(select(m.RiskBudgetDeclaration)).one()
    assert str(stored.value) == "3000"
    assert stored.unit == "INR"
    assert stored.effective_from == "2026-09-01"


def test_a_percentage_without_capital_is_refused(client, engine):
    response = client.post(
        "/budget",
        data={
            "value": "2",
            "unit": "PCT",
            "effective_from": "2026-09-01",
            "csrf_token": token(client),
        },
    )
    assert response.status_code == 400
    assert "capital" in response.text.lower()
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).all() == []


def test_a_percentage_with_capital_is_stored(client, engine):
    client.post(
        "/budget",
        data={
            "value": "2",
            "unit": "PCT",
            "capital_amount": "150000",
            "effective_from": "2026-09-01",
            "csrf_token": token(client),
        },
    )
    with make_session(engine) as sess:
        stored = sess.scalars(select(m.RiskBudgetDeclaration)).one()
    assert stored.unit == "PCT"
    assert str(stored.capital_amount) == "150000"


def test_a_declaration_effective_in_the_past_is_marked_retrospective(client, engine):
    client.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-01-01",
            "csrf_token": token(client),
        },
    )
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).one().retrospective is True


def test_a_declaration_effective_today_is_not_retrospective(client, engine):
    today = _today().isoformat()
    client.post(
        "/budget",
        data={"value": "3000", "unit": "INR", "effective_from": today, "csrf_token": token(client)},
    )
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).one().retrospective is False


def test_a_new_number_is_a_new_row_not_an_edit(client, engine):
    client.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-09-01",
            "csrf_token": token(client),
        },
    )
    client.post(
        "/budget",
        data={
            "value": "5000",
            "unit": "INR",
            "effective_from": "2026-10-01",
            "csrf_token": token(client),
        },
    )
    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.RiskBudgetDeclaration).order_by(m.RiskBudgetDeclaration.id)
        ).all()
    assert len(rows) == 2, "October's trips must keep October's number"
    assert [str(r.value) for r in rows] == ["3000", "5000"]


def test_the_history_is_shown(client):
    client.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-09-01",
            "csrf_token": token(client),
        },
    )
    client.post(
        "/budget",
        data={
            "value": "5000",
            "unit": "INR",
            "effective_from": "2026-10-01",
            "csrf_token": token(client),
        },
    )
    body = client.get("/budget").text
    assert "3,000" in body or "3000" in body
    assert "5,000" in body or "5000" in body
    assert "01 Sep 2026" in body


def test_a_zero_or_negative_budget_is_refused(client, engine):
    for bad in ("0", "-500"):
        response = client.post(
            "/budget",
            data={
                "value": bad,
                "unit": "INR",
                "effective_from": "2026-09-01",
                "csrf_token": token(client),
            },
        )
        assert response.status_code == 400
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).all() == []


def test_a_future_effective_date_is_refused(client, engine):
    """A budget for trades he has not taken is not a declaration about this history."""
    ahead = (_today() + timedelta(days=30)).isoformat()
    response = client.post(
        "/budget",
        data={"value": "3000", "unit": "INR", "effective_from": ahead, "csrf_token": token(client)},
    )
    assert response.status_code == 400
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).all() == []


def test_the_budget_needs_consent(engine):
    from services.production.accounts import auth

    with make_session(engine) as sess:
        sess.add(
            m.Trader(
                display_name="N",
                login_id="noconsent",
                password_hash=auth.hash_password("a-long-enough-password"),
                created_at=datetime.now(UTC),
                development_data=True,
            )
        )
        sess.commit()
    c = TestClient(create_app())
    csrf = CSRF.search(c.get("/login").text).group(1)
    c.post(
        "/login",
        data={"login_id": "noconsent", "password": "a-long-enough-password", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert c.get("/budget", follow_redirects=False).status_code in (302, 303)


def test_with_no_history_uploaded_the_date_starts_at_today(client):
    today = _today().isoformat()
    assert f'value="{today}"' in client.get("/budget").text


# ---------- Capital is kept whatever unit the number is in [TICKET-856] ----------

CAPITAL_INPUT = re.compile(r'<input[^>]*name="capital_amount"[^>]*>')


def capital_shown(client) -> str | None:
    found = re.search(r'value="([^"]*)"', CAPITAL_INPUT.search(client.get("/budget").text)[0])
    return found[1] if found else None


def declare(client, **fields):
    return client.post(
        "/budget",
        data={
            "value": "3000",
            "unit": "INR",
            "effective_from": "2026-09-01",
            "csrf_token": token(client),
            **fields,
        },
    )


def test_capital_typed_with_a_number_in_rupees_is_stored(client, engine):
    declare(client, capital_amount="150000")
    with make_session(engine) as sess:
        stored = sess.scalars(select(m.RiskBudgetDeclaration)).one()
    assert (str(stored.value), stored.unit, str(stored.capital_amount)) == ("3000", "INR", "150000")


def test_capital_is_still_there_when_budget_is_reopened(client):
    declare(client, capital_amount="150000")
    assert capital_shown(client) == "150000"


def test_with_no_capital_typed_none_is_stored_or_shown(client, engine):
    declare(client)
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).one().capital_amount is None
    assert not capital_shown(client)


def test_capital_does_not_change_what_a_rupee_number_is_worth(client, engine):
    from services.production.accounts import risk_budget

    declare(client, capital_amount="150000")
    with make_session(engine) as sess:
        assert (
            str(risk_budget.rupees(sess.scalars(select(m.RiskBudgetDeclaration)).one())) == "3000"
        )


def test_a_new_number_without_capital_keeps_the_last_capital_and_edits_no_row(client, engine):
    declare(client, capital_amount="150000")
    declare(client, value="5000", effective_from="2026-10-01")
    assert capital_shown(client) == "150000"
    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.RiskBudgetDeclaration).order_by(m.RiskBudgetDeclaration.id)
        ).all()
    assert [r.capital_amount is None for r in rows] == [False, True]


def test_the_newest_capital_is_the_one_shown(client):
    declare(client, capital_amount="150000")
    declare(client, capital_amount="200000", effective_from="2026-08-01")
    assert capital_shown(client) == "200000"


def test_capital_that_is_not_a_number_is_refused_not_dropped(client, engine):
    for bad in ("lots", "-5", "0", "NaN"):
        response = declare(client, capital_amount=bad)
        assert response.status_code == 400, bad
        assert "capital" in response.text.lower()
    with make_session(engine) as sess:
        assert sess.scalars(select(m.RiskBudgetDeclaration)).all() == []


def test_a_refused_form_still_shows_the_stored_capital(client):
    declare(client, capital_amount="150000")
    response = declare(client, value="nonsense")
    assert response.status_code == 400
    assert 'value="150000"' in CAPITAL_INPUT.search(response.text)[0]


# ---------- Recording the same number again adds no second line [TICKET-1175] ----------
# Gate (founder, 5 Dec 2026): the same number, unit, capital and from-date as his latest
# declaration adds no row and "What you have told us" shows it once; changing any one of
# the four still adds a line and no earlier line changes. History stays append-only.

TOLD = re.compile(
    r'<p class="table-label">What you have told us</p>\s*<table.*?</table>', re.DOTALL
)


def told_lines(client) -> int:
    """How many lines "What you have told us" shows, read off the rendered page."""
    table = TOLD.search(client.get("/budget").text)
    return table[0].split("<tbody>", 1)[1].count("<tr>") if table else 0


def stored(engine) -> list[tuple]:
    with make_session(engine) as sess:
        rows = sess.scalars(
            select(m.RiskBudgetDeclaration).order_by(m.RiskBudgetDeclaration.id)
        ).all()
        return [
            (
                r.id,
                str(r.value),
                r.unit,
                None if r.capital_amount is None else str(r.capital_amount),
                r.effective_from,
                r.declared_at,
            )
            for r in rows
        ]


def test_the_same_declaration_twice_is_one_row_then_a_different_one_is_two(client, engine):
    form = {
        "value": "3000",
        "unit": "INR",
        "capital_amount": "150000",
        "effective_from": "2026-09-01",
    }
    first = client.post(
        "/budget", data={**form, "csrf_token": token(client)}, follow_redirects=False
    )
    again = client.post(
        "/budget", data={**form, "csrf_token": token(client)}, follow_redirects=False
    )
    assert len(stored(engine)) == 1
    assert told_lines(client) == 1
    # A repeat is answered as the first one was: back to the page, nothing refused.
    assert (first.status_code, again.status_code) == (303, 303)
    assert again.headers["location"] == "/budget"
    declare(client, value="5000", capital_amount="150000")
    assert len(stored(engine)) == 2
    assert told_lines(client) == 2


@pytest.mark.parametrize(
    "changed",
    [
        {"value": "5000"},
        {"unit": "PCT", "value": "2"},
        {"capital_amount": "200000"},
        {"effective_from": "2026-10-01"},
    ],
    ids=["number", "unit", "capital", "from-date"],
)
def test_changing_any_one_of_the_four_adds_a_line_and_edits_none(client, engine, changed):
    base = (
        {"value": "2", "unit": "INR", "capital_amount": "150000"}
        if "unit" in changed
        else {"capital_amount": "150000"}
    )
    declare(client, **base)
    before = stored(engine)
    declare(client, **{**base, **changed})
    after = stored(engine)
    assert len(after) == 2
    assert after[0] == before[0], "an earlier line is never changed"


def test_dropping_the_capital_is_a_change_too(client, engine):
    declare(client, capital_amount="150000")
    declare(client)
    assert [row[3] for row in stored(engine)] == ["150000", None]


def test_only_the_latest_is_compared_so_going_back_to_an_earlier_number_is_recorded(client, engine):
    declare(client)
    declare(client, value="5000")
    declare(client)
    assert [row[1] for row in stored(engine)] == ["3000", "5000", "3000"]
    assert told_lines(client) == 3


def test_the_same_number_written_differently_is_still_the_same_number(client, engine):
    declare(client, value="3000")
    declare(client, value="3000.00")
    assert len(stored(engine)) == 1


def test_a_repeat_with_no_earlier_declaration_is_simply_recorded(client, engine):
    assert stored(engine) == []
    declare(client)
    assert len(stored(engine)) == 1
