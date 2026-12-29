"""Home after sign-in leads with the verdict and "Days worth a look" [TICKET-830].

The history is the synthetic one in test_journals_worth_writing, worked by hand there. Here:

    All option trades. TICKET-1111: every figure is after the trade's charges (the arithmetic is
    in the header of tests/helpers/journals_worth_writing.py). The ten days come to
    -9.69 -139.56 -299.40 -339.36 -499.20 -539.16 -285.16 -258.83 +0.30 -9.69 = -2,379.75, across
    27 trades: designed gross -886 less 27 trades' charges of 1,493.75, shown as 2,380 (rounded
    once, half away from zero: .75 is over half). Gross, with the five trades the fixture
    changed, it is -886. 14 Feb alone, the file's last day, is 2 x (50 - 54.84) = -9.69, shown
    as 10 (.69, away from zero).

    The three days to look at: 11 Feb 2025 (longest run, 5 trades, -285.16), 12 Feb 2025 (busiest,
    6 trades, -258.83, shown -259), 10 Feb 2025 (the worst day, 2 trades, -539.16).
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for
from tests.helpers.journals_worth_writing import FILE
from tests.helpers.upload import sign_up


def _readable(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", "", html).replace("&#39;", "'").split())


def _upload(client, body: str) -> None:
    token = token_for(client)
    sent = client.post(
        "/upload",
        files={"file": ("t.csv", body.encode(), "text/csv")},
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert sent.status_code == 303, sent.text


@pytest.fixture()
def engine(scope_environment):
    built = make_engine(os.environ["SCOPE_DB"])
    run_migrations(built)
    return built


@pytest.fixture()
def client(engine):
    signed_in = sign_up(TestClient(create_app()), engine, "HOME-1", "home-1")
    _upload(signed_in, FILE)
    return signed_in


def _card(client) -> str:
    """TICKET-1362 (was 1242's Start here card on "/"): Home carries the Start here finding as
    the "Your edge" chip on Account progress; the report is Open Scope in the top row."""
    body = client.get("/").text
    return re.search(r'<a class="hs-find".*?</a>', body, flags=re.DOTALL).group(0)


# ---------- The card ----------


def _made_money(monkeypatch) -> None:
    """Ruled on 1364 (comment 18928): Your edge shows only when its better side made money. Every
    day of this record lost but one (+0.30), so both sides of its finding lost and Home has no
    chip; here the sides are turned to money made, the same finding and its hero otherwise."""
    from types import SimpleNamespace

    from services.production.api import home_progress as HP

    real = HP.finding

    def made(card):
        if not card or not card.get("sides"):
            return real(card)
        sides = [SimpleNamespace(label=x.label, net=abs(x.net) + 1) for x in card["sides"]]
        return real(card | {"sides": sides})

    monkeypatch.setattr(HP, "finding", made)


def test_the_card_is_your_edge_in_place_of_the_verdict_card(client, monkeypatch):
    body = client.get("/").text
    assert 'class="scope-card' not in body and "data-start-here=" not in body
    assert 'class="hs-find"' not in body  # both sides lost: no edge (ruled on 1364)
    _made_money(monkeypatch)
    assert _readable(_card(client)).startswith("Your edge")


def test_the_card_no_longer_leads_with_the_share(client, monkeypatch):
    _made_money(monkeypatch)
    card = _readable(_card(client))
    assert "of your losses" not in card
    assert "%" not in card


def test_your_edge_opens_the_screen_the_scopes_start_here_opens(client, monkeypatch):
    _made_money(monkeypatch)
    scope = client.get("/mirror").text
    at = scope.index("data-start-here=")
    card = scope[scope.rindex("<section", 0, at) : scope.index("</section>", at)]
    hero = re.search(r'href="(/scope/hero/[^"]+)"', card).group(1)
    assert f'href="{hero}"' in _card(client)
    # The report still leads with the verdict. Changed by hand (Scope's first page as one story,
    # 26 Dec 2026): the result in one line, the same -2,380 of this all-options record.
    lead = re.search(r"<h1[^>]*>(.*?)</h1>", scope, flags=re.DOTALL).group(1)
    assert _readable(lead) == "Your trades lost ₹2,380."


def test_home_still_goes_to_the_report(client):
    body = client.get("/").text
    assert '<a class="btn btn--primary hs-btn" href="/mirror">Open Scope</a>' in body
    assert "Open your report" not in body and "Open the Scope" not in body


def test_home_says_which_file_it_read(client):
    assert "From your file of" in _readable(client.get("/").text)


def test_the_card_splits_options_from_the_rest_only_when_both_exist(client):
    assert "Stocks, ETFs and futures" not in client.get("/").text


# ---------- Days worth a look ----------


# TICKET-1364: the days list left Home (ruled: no repeating on Home what is inside Scope); the
# same list, from the same function (days_worth_a_look.to_start_with), is "Days worth a look"
# on the Journal tab (TICKET-1387). The tests below read it there, and a day's trades and
# rupees on that day's own Journal.


def _rows(client) -> list[str]:
    return re.findall(
        r'<a class="jx-worth__row".*?</a>', client.get("/journals").text, flags=re.DOTALL
    )


def _day_page(client, row: str) -> str:
    href = re.search(r'href="(/journals/\d+)"', row).group(1)
    return client.get(f"{href}?then=day").text


def test_the_days_list_left_home_for_your_journals(client):
    body = client.get("/").text
    assert "Days worth a look" not in body and "Latest Journals" not in body
    assert _rows(client), "Your Journals lists no day"


def test_the_three_days_are_the_ones_the_report_named_in_its_order(client):
    days = [re.search(r"\d\d \w{3} \d{4}", _readable(r)).group(0) for r in _rows(client)[:3]]
    assert days == ["11 Feb 2025", "12 Feb 2025", "10 Feb 2025"]


@pytest.mark.parametrize(
    ("index", "why", "trades", "rupees"),
    [
        (0, "Your longest losing run: 4 losses in a row", 5, "−₹285"),
        (1, "Your busiest day: 6 trades", 6, "−₹259"),
        (2, "This was one of your five worst days", 2, "−₹539"),
    ],
)
def test_each_day_says_why_and_its_trades_and_rupees(client, index, why, trades, rupees):
    row = _rows(client)[index]
    assert why in _readable(row)
    day = _day_page(client, row)
    assert day.count('<li class="jx-tl__trade"') == trades  # the day's timeline (1390)
    assert f"finished {rupees}." in _readable(day)


def test_a_day_links_its_journal(client, engine):
    with make_session(engine) as sess:
        journal = sess.scalars(
            select(m.Journal).where(m.Journal.period_start == "2025-02-11")
        ).one()
        wanted = journal.id
    assert f'href="/journals/{wanted}"' in _rows(client)[0]


def test_your_journals_stays_a_way_to_every_day_from_home(client):
    """Home's nav carries the Journal tab, where every day is."""
    nav = re.search(r'<nav class="bottom-nav".*?</nav>', client.get("/").text, re.DOTALL)
    assert nav is not None and 'href="/journals"' in nav.group(0)


def test_journals_that_cover_more_than_a_day_keep_the_latest_under_their_own_name(client, engine):
    """A flag is about a day. With no single-day Journal, nothing can be named: latest it is."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "home-1")).one()
        imp = sess.scalars(select(m.Import)).one()
        for journal in sess.scalars(select(m.Journal)).all():
            sess.delete(journal)
        sess.add(
            m.Journal(
                trader_id=trader.id,
                import_id=imp.id,
                unit=s.JournalUnit.WEEK,
                period_start="2025-02-10",
                period_end="2025-02-14",
                version_no=1,
                generated_at=datetime.now(UTC),
                opened_at=None,
                trip_ids=json.dumps([]),
                sections="{}",
            )
        )
        sess.commit()
    # The Journal tab names no day worth a look and lists no day; every Journal, this one
    # included, is a tap away on "Every day" (TICKET-1387).
    tab = client.get("/journals").text
    assert _rows(client) == []
    assert "This was one of your five worst days" not in tab
    assert 'href="/journals/catch-up"' in tab
    assert "Your Journals start with your first upload" not in tab


# ---------- What stays, and the empty states ----------


def test_the_upload_is_the_top_rows_button(client):
    """TICKET-1362: the big upload card left Home; Upload new trades is in the top row."""
    body = client.get("/").text
    assert '<a class="btn btn--secondary hs-btn" href="/connect">Upload new trades</a>' in body
    assert "A new file replaces the days it covers." not in _readable(body)


def test_no_upload_yet_still_goes_where_the_trader_belongs(engine):
    fresh = sign_up(TestClient(create_app()), engine, "HOME-2", "home-2")
    assert fresh.get("/", follow_redirects=False).status_code == 303


def test_a_record_with_no_journal_yet_has_its_net_and_no_empty_list(engine):
    """One day, the file's last: it has a result but no Journal, so no list and no heading. Its
    result is Account progress's Net P&L (TICKET-1362: the verdict sentence left Home)."""
    one_day = (
        "\n".join(
            FILE.split("\n")[:1]
            + [row for row in FILE.split("\n")[1:] if row.startswith("2025-02-14")]
        )
        + "\n"
    )
    signed_in = sign_up(TestClient(create_app()), engine, "HOME-3", "home-3")
    _upload(signed_in, one_day)
    body = signed_in.get("/").text
    assert re.search(r'hs-kpi__fig num num--loss">−₹10<', body)  # -9.69, above
    assert "Days worth a look" not in body
    assert "Latest Journals" not in body
