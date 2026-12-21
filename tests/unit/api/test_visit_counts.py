"""TICKET-1256: the path from the link to a first report counted step by step.

Gate 1: one is added to a day's count each time the server serves the door, the sample's home or
the login screen to someone signed out; nothing about the visitor is stored with it.
Gate 2: a link-preview fetcher or a known crawler is not counted.
Gate 3: "Who came and how far" starts with those three counts, above the steps it has today.
Gate 4: no third-party script, pixel or cookie is added; /events keeps its vocabulary.

Every expected count below is worked by hand in the test (one visit, one count).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from services.production.api import routes_events
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.admin_page import add_trader, admin_client, admin_page_app, signed_in

STEPS = {"door": "/", "sample": "/sample", "login": "/login"}
BROWSER = {"user-agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120 Mobile Safari/537.36"}
FETCHERS = (
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "WhatsApp/2.23.20 A",
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Twitterbot/1.0",
    "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
    "TelegramBot (like TwitterBot)",
    "LinkedInBot/1.0 (compatible; Mozilla/5.0; Apache-HttpClient +http://www.linkedin.com)",
    "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
    "Discordbot/2.0; +https://discordapp.com",
)


@pytest.fixture()
def app(monkeypatch):
    return admin_page_app(monkeypatch)


@pytest.fixture()
def engine(app):
    return app.state.engine


def counts(engine) -> dict[str, int]:
    with make_session(engine) as sess:
        rows = sess.execute(select(m.VisitCount.step, m.VisitCount.n)).all()
    totals: dict[str, int] = {}
    for step, n in rows:
        totals[step] = totals.get(step, 0) + n
    return totals


def visitor(app) -> TestClient:
    return TestClient(app)


# ---------- Gate 1: one is added each time ----------


@pytest.mark.parametrize("step", STEPS)
def test_one_is_added_each_time_a_signed_out_visitor_is_served(app, engine, step):
    client = visitor(app)
    assert client.get(STEPS[step], headers=BROWSER).status_code == 200
    assert counts(engine) == {step: 1}
    client.get(STEPS[step], headers=BROWSER)
    assert counts(engine) == {step: 2}, "a trader who opens it twice counts twice"


def test_the_three_steps_are_counted_apart(app, engine):
    client = visitor(app)
    for path in ("/", "/", "/sample", "/login", "/login", "/login"):
        client.get(path, headers=BROWSER)
    assert counts(engine) == {"door": 2, "sample": 1, "login": 3}


def test_a_day_has_one_row_a_step_and_a_new_day_starts_a_new_row(app, engine, monkeypatch):
    from services.production.api import visits

    client = visitor(app)
    monkeypatch.setattr(visits, "_now", lambda: datetime(2026, 12, 20, 20, 0, tzinfo=UTC))
    client.get("/", headers=BROWSER)
    client.get("/", headers=BROWSER)  # 20 Dec 20:00 UTC is 21 Dec 01:30 in India
    monkeypatch.setattr(visits, "_now", lambda: datetime(2026, 12, 21, 20, 0, tzinfo=UTC))
    client.get("/", headers=BROWSER)  # 22 Dec 01:30 in India
    with make_session(engine) as sess:
        rows = sess.execute(
            select(m.VisitCount.day, m.VisitCount.step, m.VisitCount.n).order_by(m.VisitCount.day)
        ).all()
    assert [(d.isoformat(), s, n) for d, s, n in rows] == [
        ("2026-12-21", "door", 2),
        ("2026-12-22", "door", 1),
    ]


def test_a_signed_in_trader_is_not_counted_at_the_door_the_sample_or_login(app, engine):
    trader_id = add_trader(engine, "someone")
    client = signed_in(app, trader_id)
    for path in ("/sample", "/login"):
        client.get(path, headers=BROWSER)
    client.get("/", headers=BROWSER, follow_redirects=False)
    assert counts(engine) == {}


def test_a_page_that_is_not_one_of_the_three_counts_nothing(app, engine):
    client = visitor(app)
    for path in ("/signup", "/sample/chapter/1", "/health", "/nowhere"):
        client.get(path, headers=BROWSER)
    assert counts(engine) == {}


def test_a_failed_count_does_not_break_the_page(app, engine, monkeypatch):
    from services.production.api import visits

    def broken(*_a, **_k):
        raise RuntimeError("database is gone")

    monkeypatch.setattr(visits, "_add_one", broken)
    assert visitor(app).get("/", headers=BROWSER).status_code == 200


# ---------- Nothing about the visitor is stored ----------


def test_the_table_holds_a_day_a_step_and_a_count_and_nothing_else(app, engine):
    columns = {c["name"] for c in inspect(engine).get_columns("visit_count")}
    assert columns == {"day", "step", "n"}


def test_what_the_visitor_sent_is_nowhere_in_the_database(app, engine):
    client = visitor(app)
    client.cookies.set("tracker", "COOKIE-MARK-7731")
    client.get(
        "/",
        headers={
            "user-agent": "Mozilla/5.0 UA-MARK-5521",
            "x-forwarded-for": "203.0.113.77",
            "referer": "https://example.test/REF-MARK-9913",
        },
    )
    with engine.connect() as conn:
        raw = conn.connection.driver_connection
        dump = "\n".join(raw.iterdump())
    for mark in ("COOKIE-MARK-7731", "UA-MARK-5521", "203.0.113.77", "REF-MARK-9913"):
        assert mark not in dump


def test_counting_sets_no_cookie_and_adds_no_third_party_script(app):
    page = visitor(app).get("/", headers=BROWSER)
    assert "set-cookie" not in page.headers
    assert "<script" not in page.text or "src=\"http" not in page.text
    for path in STEPS.values():
        response = visitor(app).get(path, headers=BROWSER)
        assert 'src="http' not in response.text and "set-cookie" not in response.headers


# ---------- Gate 2: fetchers and crawlers are not counted ----------


@pytest.mark.parametrize("agent", FETCHERS)
@pytest.mark.parametrize("path", STEPS.values())
def test_a_link_preview_fetcher_or_crawler_is_served_and_not_counted(app, engine, agent, path):
    response = visitor(app).get(path, headers={"user-agent": agent})
    assert response.status_code == 200
    assert counts(engine) == {}


# ---------- Gate 3: the admin page ----------


def test_the_admin_page_starts_who_came_with_the_three_counts_above_todays_steps(app, engine):
    client = visitor(app)
    for path in ("/", "/", "/sample", "/login", "/login", "/login"):
        client.get(path, headers=BROWSER)
    page = admin_client(app, engine).get("/admin").text
    section = page[page.index("Who came and how far") : page.index("Traders</h2>")]
    door = section.index("Opened the door")
    sample = section.index("Opened the sample")
    login = section.index("Opened the login screen")
    assert door < sample < login < section.index("Signed up")
    assert "<td>Opened the door</td><td class=\"table__num\">2</td>" in section
    assert "<td>Opened the sample</td><td class=\"table__num\">1</td>" in section
    assert "<td>Opened the login screen</td><td class=\"table__num\">3</td>" in section


def test_the_admin_page_says_pages_served_and_that_the_teams_visits_are_in(app, engine):
    text = admin_client(app, engine).get("/admin").text
    section = text[text.index("Who came and how far") : text.index("Traders</h2>")]
    assert "Pages served, not people" in section
    assert "opens it twice counts twice" in section
    assert "our own visits are in the count" in section


def test_the_last_7_days_column_counts_only_recent_days(app, engine):
    from datetime import date

    from services.production.api import admin_view

    now = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)  # a Monday, 11:30 in India
    with make_session(engine) as sess:
        sess.add_all(
            [
                m.VisitCount(day=date(2026, 12, 21), step="door", n=4),  # today
                m.VisitCount(day=date(2026, 12, 15), step="door", n=3),  # 6 days ago: in
                m.VisitCount(day=date(2026, 12, 14), step="door", n=5),  # 7 days ago: out
                m.VisitCount(day=date(2026, 12, 1), step="sample", n=2),
            ]
        )
        sess.commit()
        built = admin_view.build(sess, running_version="x", production=False, now=now)
    rows = {r["label"]: (r["all_time"], r["last_7_days"]) for r in built["visits"]}
    assert rows == {
        "Opened the door": (12, 7),  # 4+3+5 ; 4+3
        "Opened the sample": (2, 0),
        "Opened the login screen": (0, 0),
    }


def test_an_empty_table_reads_zero_on_each_line(app, engine):
    text = admin_client(app, engine).get("/admin").text
    assert '<td>Opened the door</td><td class="table__num">0</td>' in text


# ---------- Gate 4: the dwell endpoint is unchanged ----------


def test_the_dwell_vocabulary_is_unchanged():
    assert routes_events.SURFACES == {"mirror_line", "journal_section"}
    assert routes_events.EVENTS == {"view", "drawer_open", "leave"}


def test_events_does_not_take_the_three_steps(app, engine):
    trader_id = add_trader(engine, "someone")
    client = signed_in(app, trader_id)
    for surface in ("door", "sample", "login", "visit"):
        client.post(
            "/events", json={"events": [{"surface": surface, "key": "x", "event": "view"}]}
        )
    with make_session(engine) as sess:
        assert sess.scalars(select(m.DwellEvent)).all() == []


def test_the_app_still_builds_without_a_visit_table_being_a_trader_table():
    columns = {c.name for c in m.VisitCount.__table__.columns}
    assert not {"trader_id", "ip", "address", "user_agent", "cookie", "session"} & columns
    assert create_app() is not None
