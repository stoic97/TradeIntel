"""TICKET-1403: the Account hero, your record beside "Keep it fresh" (epic TICKET-1401).

Gate 1: "Your record": his trade count and "From {first} to {last}, {n} trading days.", the two
dates exactly as Home's Account progress prints its span, so the two pages never differ.
Gate 2: the freshness line: "Up to date." when his last trade is today or yesterday; "Your latest
trades are {n} days old." within a week; otherwise "Your file ends {date}. Everything Scope shows
stops there." With no trades: "No trades yet."
Rulings on gate 2 (rikk, 24 Dec): the days are trading days, on the exchange calendar the sync and
the missed days read, so a Monday after a Friday trade is up to date; and "No trades yet." is only
for a trader with no trades.
Gate 3: "Keep it fresh": with a broker he can connect and hasn't (Row.connect_href), "Connect
{broker}, and fetch your trades in one tap." with "Connect {broker} ›" to that broker's connect
page and "Or upload a tradebook"; otherwise "Bring in your newest trades." with "Upload a
tradebook ›" and "Or connect a broker". The broker card never repeats the connect link.
Gate 4: Home's stale-file line (home_found.band) links to this hero's "Keep it fresh".
Gate 5: nothing here says "read-only" or that Scope cannot place orders.
Review of 1402 round 2 (rikk, 23 Dec): the hero's links are 44 px taps, as the page's others are.

Today is moved through year_view.today, the IST day Home's stale line reads. The dates are read
off Home's own page. Every login, token and file is made up.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import year_view as YV
from services.production.api import your_accounts
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from tests.helpers import worlds
from tests.helpers.dhan_fake import CLEAN_AS_API, FakeDhan, made_up_token
from tests.helpers.form_token import token_for
from tests.helpers.upload import DUPES, upload

DHAN_ID = "1000000001"
KEEP = "keep-it-fresh"


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _main(page: str) -> str:
    found = re.search(r"<main\b.*?</main>", page, flags=re.S)
    assert found, "the page has a <main>"
    return found.group(0)


def _hero(client) -> str:
    page = client.get("/account")
    assert page.status_code == 200
    found = re.search(
        r'<section class="[^"]*\bhs-ap\b[^"]*\bax-hero\b[^"]*".*?</section>', page.text, re.S
    )
    assert found, "the Account page has its hero"
    return found.group(0)


def _part(hero: str, css: str) -> str:
    found = re.search(
        rf'<div class="{css}"[^>]*>.*?(?=<div class="ax-hero__|</section>)', hero, re.S
    )
    assert found, f"the hero has .{css}"
    return found.group(0)


def _homes_span(client) -> tuple[str, str]:
    """The span Home's Account progress prints, as it prints it."""
    home = client.get("/")
    assert home.status_code == 200
    found = re.search(r'class="hs-ap__span">([^<]+) – ([^<]+)<', home.text)
    assert found, "Home's Account progress prints its span"
    return found.group(1), found.group(2)


def _day(printed: str) -> date:
    return datetime.strptime(f"{printed} +0530", "%d %b %Y %z").date()  # an IST day


def _on(monkeypatch, day: date) -> None:
    monkeypatch.setattr(YV, "today", lambda: day)


def _record(engine) -> tuple[int, int]:
    """His trades and his trading days, counted from his trips."""
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        trips, _imp = loader.load_for(sess, trader)
        return len(trips), len({t.trading_day for t in trips})


def _rows(engine) -> tuple[your_accounts.Row, ...]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == worlds.LOGIN_ID)).one()
        return your_accounts.for_trader(sess, trader).rows


def _connect_dhan(client) -> None:
    client.app.state.dhan_transport = FakeDhan(CLEAN_AS_API)
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303, answer.text[:300]


# ---------- gate 1: your record, with Home's own span ----------


def test_your_record_says_his_trades_and_homes_own_span(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    first, last = _homes_span(client)
    trades, days = _record(engine)
    record = _text(_part(_hero(client), "ax-hero__left"))
    assert record.startswith("Your record")
    assert f"{trades:,} trades" in record
    noun = "trading day" if days == 1 else "trading days"  # the made-up file has one day
    assert f"From {first} to {last}, {days:,} {noun}." in record


def test_the_record_comes_before_keep_it_fresh(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    hero = _hero(client)
    left, right = hero.find('class="ax-hero__left"'), hero.find('class="ax-hero__right"')
    assert -1 < left < right, "Your record, then Keep it fresh"
    assert re.search(r'aria-labelledby="ax-hero-title"', hero)
    assert re.search(r'id="ax-hero-title"[^>]*>Your record<', hero)


# ---------- gate 2: how fresh it is ----------


def _freshness(client) -> tuple[str, str]:
    """The freshness line's tone and its words."""
    fresh = re.search(r'<p class="ax-fresh ax-fresh--(\w+)">(.*?)</p>', _hero(client), re.S)
    assert fresh, "the record has its freshness line"
    return fresh.group(1), _text(fresh.group(2))


# The small file's last trade is on Wednesday 14 Oct 2026; Tuesday 20 Oct is an NSE holiday.
@pytest.mark.parametrize(
    ("later", "behind", "tone"),
    [
        (0, 0, "ok"),
        (1, 1, "ok"),
        (2, 2, "ok"),
        (4, 2, "ok"),  # the Sunday: the weekend adds nothing
        (5, 3, "ok"),
        (6, 3, "ok"),  # the holiday adds nothing
        (12, 7, "ok"),
        (13, 8, "old"),
        (40, 27, "old"),
    ],
)
def test_the_freshness_line_by_how_old_his_last_trade_is(engine, monkeypatch, later, behind, tone):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _first, last = _homes_span(client)
    assert _day(last) == date(2026, 10, 14)
    _on(monkeypatch, _day(last) + timedelta(days=later))
    if behind <= 1:
        said = "Up to date."
    elif behind <= 7:
        said = f"Your latest trades are {behind} days old."
    else:
        said = f"Your file ends {last}. Everything Scope shows stops there."
    assert _freshness(client) == (tone, said)


def _upload_trades_of(client, tmp_path, day: date) -> None:
    """The small made-up file, its trades moved to this day."""
    book = (DUPES / "clean.csv").read_text(encoding="utf-8")
    assert "2026-10-14" in book
    moved = tmp_path / "moved.csv"
    moved.write_text(book.replace("2026-10-14", day.isoformat()), encoding="utf-8")
    upload(client, moved)


def test_on_a_monday_after_a_friday_trade_nothing_is_old(client, monkeypatch, tmp_path):
    friday, monday = date(2026, 10, 9), date(2026, 10, 12)
    assert (friday.weekday(), monday.weekday()) == (4, 0)
    _upload_trades_of(client, tmp_path, friday)
    _on(monkeypatch, monday)
    assert _freshness(client) == ("ok", "Up to date.")
    _on(monkeypatch, monday + timedelta(days=1))
    assert _freshness(client) == ("ok", "Your latest trades are 2 days old.")


def test_an_exchange_holiday_is_not_a_day_he_is_behind(client, monkeypatch, tmp_path):
    monday, wednesday = date(2026, 10, 19), date(2026, 10, 21)  # NSE was shut on the Tuesday
    _upload_trades_of(client, tmp_path, monday)
    _on(monkeypatch, wednesday)
    assert _freshness(client) == ("ok", "Up to date.")
    _on(monkeypatch, wednesday + timedelta(days=1))
    assert _freshness(client) == ("ok", "Your latest trades are 2 days old.")


def test_a_weekday_the_calendar_has_no_data_for_counts_as_the_sync_counts_it():
    """The after-close sync runs on such a day, so his record can be behind by it."""
    far = date(2099, 1, 5)  # a Monday long after any announced list
    assert far.weekday() == 0
    assert your_accounts.trading_days_behind(far - timedelta(days=3), far) == 1


def test_a_record_with_trades_but_no_candles_never_says_no_trades(engine, monkeypatch):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    first, last = _homes_span(client)
    trades, _days = _record(engine)
    real = mx.running_results
    monkeypatch.setattr(
        mx,
        "running_results",
        lambda trips: [replace(run, candles={f: () for f in run.candles}) for run in real(trips)],
    )
    _on(monkeypatch, _day(last))
    record = _text(_part(_hero(client), "ax-hero__left"))
    assert "No trades yet." not in record
    assert f"{trades:,} trades" in record
    assert f"From {first} to {last}, 1 trading day." in record
    assert _freshness(client) == ("ok", "Up to date.")


def test_with_no_trades_the_record_says_so(client):
    record = _text(_part(_hero(client), "ax-hero__left"))
    assert "No trades yet." in record
    assert "From " not in record and "trading days" not in record
    assert "Up to date." not in record


# ---------- gate 3: keep it fresh ----------


def test_a_broker_he_can_connect_is_the_one_tap(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    (row,) = _rows(engine)
    assert row.connect_href, "the made-up file's broker can be connected"
    name = row.broker.name
    keep = _part(_hero(client), "ax-hero__right")
    said = _text(keep)
    assert said.startswith("Keep it fresh")
    assert f"Connect {name}, and fetch your trades in one tap." in said
    assert (
        "No file to download. Your Journal, your challenge and your numbers all read the newest "
        "trades." in said
    )
    button = rf'<a class="[^"]*\bbtn\b[^"]*" href="{row.connect_href}">Connect {name} ›</a>'
    assert re.search(button, keep)
    assert re.search(
        r'<a class="[^"]*" href="/upload\?mode=upload">Or upload a tradebook</a>', keep
    )
    assert "Bring in your newest trades." not in said


def test_the_broker_card_never_repeats_the_connect_link(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    (row,) = _rows(engine)
    main = _main(client.get("/account").text)
    assert main.count(f'href="{row.connect_href}"') == 1, "only the hero's Connect"
    assert main.index(f'href="{row.connect_href}"') < main.index('class="card ax-brokers"')


def test_with_his_broker_connected_he_is_asked_for_his_newest_trades(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _connect_dhan(client)
    assert not any(r.connect_href for r in _rows(engine))
    keep = _part(_hero(client), "ax-hero__right")
    said = _text(keep)
    assert "Bring in your newest trades." in said
    assert "Your Journal, your challenge and your numbers all read the newest trades." in said
    assert "No file to download." not in said
    assert "fetch your trades in one tap" not in said
    button = r'<a class="[^"]*\bbtn\b[^"]*" href="/upload\?mode=upload">Upload a tradebook ›</a>'
    assert re.search(button, keep)
    assert re.search(r'<a class="[^"]*" href="/connect">Or connect a broker</a>', keep)


def test_with_nothing_uploaded_he_is_asked_for_his_newest_trades(client):
    said = _text(_part(_hero(client), "ax-hero__right"))
    assert "Bring in your newest trades." in said
    assert "Upload a tradebook ›" in said and "Or connect a broker" in said


# ---------- gate 4: Home's stale line links here ----------


def test_homes_stale_line_links_to_keep_it_fresh(engine, monkeypatch):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    _first, last = _homes_span(client)
    _on(monkeypatch, _day(last) + timedelta(days=40))
    home = client.get("/").text
    stale = re.search(r'<div class="hm-up">.*?</a>\s*</div>', home, re.S)
    assert stale, "Home says Scope hasn't seen his trades"
    assert "Scope hasn't seen your trades since" in _text(stale.group(0))
    assert re.search(rf'href="/account#{KEEP}"', stale.group(0))
    assert re.search(rf'<div class="ax-ask" id="{KEEP}"', _hero(client))


# ---------- gate 5: no promise that is not signed ----------

UNSIGNED = re.compile(r"read[- ]only|place (an )?orders?|can(no|')t place|cannot trade", re.I)


def test_the_hero_makes_no_read_only_or_orders_claim(engine, monkeypatch):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    heroes = [_hero(client)]
    _first, last = _homes_span(client)
    _on(monkeypatch, _day(last))
    heroes.append(_hero(client))
    _connect_dhan(client)
    heroes.append(_hero(client))
    for hero in heroes:
        assert not UNSIGNED.search(_text(hero)), _text(hero)


def test_the_empty_hero_makes_no_read_only_or_orders_claim(client):
    hero = _hero(client)
    assert not UNSIGNED.search(_text(hero)), _text(hero)


# ---------- review: the hero's links are 44 px taps, as the rest of the page's ----------

HERO_TAPS = (".ax-cta__btn", ".ax-cta__alt")


def _tall_selectors(css: str) -> set[str]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return {
        part.strip()
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if "min-height: var(--tap-min)" in body
        for part in selectors.split(",")
    }


def test_the_heros_two_links_are_44_px_taps():
    css = Path("services/production/api/static/css/pages/account.css").read_text(encoding="utf-8")
    tall = _tall_selectors(css)
    assert set(HERO_TAPS) <= tall, set(HERO_TAPS) - tall


def test_every_link_in_the_hero_carries_a_tall_class(engine):
    client = worlds.client_of(worlds.SMALL_FILE, engine)
    heroes = [_hero(client)]
    _connect_dhan(client)
    heroes.append(_hero(client))
    for hero in heroes:
        links = re.findall(r"<a\b[^>]*>", hero)
        assert len(links) == 2, links
        for link in links:
            assert re.search(r'class="[^"]*\bax-cta__(btn|alt)\b', link), link
