"""The Journal day names the moment it turned [TICKET-1150].

Gate (approved 1 Dec 2026):
1. On a Journal day where he opened a trade right after two straight losses (chapter 3's
   condition, mx.two_straight_losses on same-day trades), one line names the moment in
   counts: "Your second loss in a row closed at 11:20. You opened 4 more trades after it."
   Counts and times only: no rupees beside it, no advice verb, no cause.
2. The line reads the same function and population as chapter 3 and the hub's "After two
   straight losses" figure, so the three never disagree on a day.
3. The report pages' links to that day's Journal (the losing-run and worst-days pages)
   open at this line (an anchor).
4. Rendered-page tests: the line on a made-up day with two losses then more trades; no line
   on a day without; the link lands on the anchor.

The record is made up, six weekdays, one instrument. The expected times and counts are
worked by hand from the trades below, typed before the first run:

  2026-03-02  09:20-09:30 -500 | 10:00-11:20 -300 | then four trades, each a loss:
              11:30, 11:50, 12:10, 12:30. The first two are the two straight losses; the
              second closed at 11:20. Each of the four opened with the last two resolved
              trades both losses, so the day has 4 in the condition.
  2026-03-03  win, win, loss: never two losses in a row. No line.
  2026-03-04  win, then losses closing 10:10 and 10:45, then one more trade at 11:00.
              Second loss closed at 10:45; 1 in the condition.
  2026-03-05, 03-06, 03-09  a win then a loss: only one trade is resolved before the second
              entry, so neither is in the population. No line.
  2026-03-10  the same shape, only so that 03-09 is a complete day with a Journal.
  Chapter 3's count for the record is 4 + 1 = 5.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.journals import PASSWORD, _sign_in, journals_engine

LINE_A = "Your second loss in a row closed at 11:20. You opened 4 more trades after it."
LINE_C = "Your second loss in a row closed at 10:45. You opened 1 more trade after it."
ANCHOR = "the-moment"

# (day, entry, exit, net) in IST, written as the broker's file would give them.
MADE_UP = [
    ("2026-03-02", "09:20", "09:30", -500), ("2026-03-02", "10:00", "11:20", -300),
    ("2026-03-02", "11:30", "11:40", -200), ("2026-03-02", "11:50", "12:00", -200),
    ("2026-03-02", "12:10", "12:20", -200), ("2026-03-02", "12:30", "12:40", -200),
    ("2026-03-03", "09:20", "09:30", 400), ("2026-03-03", "10:00", "10:10", 300),
    ("2026-03-03", "10:30", "10:40", -100),
    ("2026-03-04", "09:20", "09:30", 200), ("2026-03-04", "10:00", "10:10", -400),
    ("2026-03-04", "10:30", "10:45", -400), ("2026-03-04", "11:00", "11:10", -100),
    ("2026-03-05", "09:30", "09:50", 100), ("2026-03-05", "10:30", "10:50", -1000),
    ("2026-03-06", "09:30", "09:50", 100), ("2026-03-06", "10:30", "10:50", -900),
    ("2026-03-09", "09:30", "09:50", 100), ("2026-03-09", "10:30", "10:50", -400),
    # The newest day has no Journal yet (a period must be complete), and a median of two
    # trades a day is what makes the Journals daily.
    ("2026-03-10", "09:30", "09:50", 100), ("2026-03-10", "10:30", "10:50", -100),
]


def _seed(sess) -> None:
    from services.production.accounts import auth

    trader = m.Trader(display_name="Made up", login_id="mm",
                      password_hash=auth.hash_password(PASSWORD),
                      created_at=datetime.now(UTC), development_data=True)
    sess.add(trader)
    sess.flush()
    raw = m.RawFile(trader_id=trader.id, sha256="e" * 64, original_name="f.csv",
                    size=1, stored_path="/tmp/f", uploaded_at=datetime.now(UTC))
    sess.add(raw)
    sess.flush()
    imp = m.Import(trader_id=trader.id, raw_file_id=raw.id, source_account="A",
                   adapter_id="dhan_tradebook_v1", adapter_version="1",
                   filemap_version="1", code_version="fixturesha",
                   outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
                   rows_in=len(MADE_UP), rows_parsed=len(MADE_UP), rows_excluded=0,
                   fees_available=False, version_no=1, trips_reconstructed=len(MADE_UP),
                   density_default_unit="day", created_at=datetime.now(UTC))
    sess.add(imp)
    sess.flush()
    for n, (day, entry, leave, net) in enumerate(MADE_UP, start=1):
        sess.add(m.Trip(
            import_id=imp.id, trip_id=f"x{n:02d}", trading_day=day,
            exchange="MCX", symbol="WIDGETOIL", segment="OPT", direction="LONG",
            entry_ts=datetime.fromisoformat(f"{day}T{entry}:00+05:30"),
            exit_ts=datetime.fromisoformat(f"{day}T{leave}:00+05:30"),
            quantity=100, entry_price=Decimal(100), exit_price=Decimal(100),
            gross=Decimal(net), fees=Decimal(0), net=Decimal(net), fees_available=False,
            risk_unit_source=s.RiskUnitSourceV1("declared_budget")))
    sess.add(m.ConsentEvent(trader_id=trader.id, purpose=s.ConsentPurpose.DIAGNOSIS,
                            scope="v1", terms_version=CONSENT_TEXT.version, granted=True,
                            at=datetime.now(UTC), method="web", wording_shown="x" * 100))
    sess.commit()
    trips, current = loader.load_for(sess, trader)
    gen.generate(sess, trader=trader, imp=current, trips=trips)
    sess.commit()


@pytest.fixture()
def engine():
    engine = journals_engine()
    with make_session(engine) as sess:
        _seed(sess)
    return engine


@pytest.fixture()
def client(engine):
    return _sign_in("mm")


def day_ids(engine) -> dict[str, int]:
    with make_session(engine) as sess:
        rows = sess.scalars(select(m.Journal).where(
            m.Journal.period_start == m.Journal.period_end)).all()
        return {j.period_start: j.id for j in rows}


def the_line(html: str) -> str | None:
    found = re.search(rf'<p[^>]*id="{ANCHOR}"[^>]*>(.*?)</p>', html, re.DOTALL)
    return " ".join(re.sub(r"<[^>]+>", " ", found.group(1)).split()) if found else None


def record_of(engine) -> list[mx.Trip]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        return loader.load_for(sess, trader)[0]


# ---------- Gate 1 and 4: the line, in the gate's words, on the day that has the moment ----------


def test_the_record_has_the_days_the_tests_assume(engine):
    """The control: the made-up days exist as day Journals, and A is in chapter 3's condition."""
    ids = day_ids(engine)
    assert set(ids) == {"2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05",
                        "2026-03-06", "2026-03-09"}
    record = record_of(engine)
    per_day = {}
    result = mx.two_straight_losses(mx.same_day_trips(record))
    by_id = {t.trip_id: t for t in record}
    for trip_id in result.condition_trip_ids:
        day = by_id[trip_id].trading_day
        per_day[day] = per_day.get(day, 0) + 1
    assert per_day == {"2026-03-02": 4, "2026-03-04": 1}


def test_a_day_with_two_losses_then_more_trades_names_the_moment(client, engine):
    html = client.get(f"/journals/{day_ids(engine)['2026-03-02']}").text
    assert the_line(html) == LINE_A


def test_the_line_carries_no_rupees_no_advice_and_no_cause(client, engine):
    line = the_line(client.get(f"/journals/{day_ids(engine)['2026-03-02']}").text)
    assert line is not None
    assert not re.search(r"Rs|₹|\d{3,}", line), line
    assert not re.search(r"\b(should|avoid|stop|try|consider|wait|must|because)\b", line, re.IGNORECASE)


def test_one_trade_after_the_second_loss_is_one_trade(client, engine):
    html = client.get(f"/journals/{day_ids(engine)['2026-03-04']}").text
    assert the_line(html) == LINE_C


# ---------- Gate 4: no line on a day without the condition (and not an empty one) ----------


@pytest.mark.parametrize("day", ["2026-03-03", "2026-03-05", "2026-03-06", "2026-03-09"])
def test_a_day_without_the_condition_shows_no_line(client, engine, day):
    html = client.get(f"/journals/{day_ids(engine)[day]}").text
    assert f'id="{ANCHOR}"' not in html
    assert "second loss in a row" not in html


# ---------- Gate 2: the line is chapter 3's count, from the same function ----------


def test_each_days_line_is_chapter_threes_count_of_that_days_trades(client, engine):
    record = record_of(engine)
    result = mx.two_straight_losses(mx.same_day_trips(record))
    by_id = {t.trip_id: t for t in record}
    want: dict[str, int] = {}
    for trip_id in result.condition_trip_ids:
        day = by_id[trip_id].trading_day
        want[day] = want.get(day, 0) + 1
    said: dict[str, int] = {}
    for day, journal_id in day_ids(engine).items():
        line = the_line(client.get(f"/journals/{journal_id}").text)
        if line:
            said[day] = int(re.search(r"opened (\d+) more trades?", line).group(1))
    assert said == want and said, (said, want)


def test_the_days_lines_add_up_to_chapter_threes_figure_and_the_hubs(client, engine):
    total = 0
    for journal_id in day_ids(engine).values():
        line = the_line(client.get(f"/journals/{journal_id}").text)
        if line:
            total += int(re.search(r"opened (\d+) more trades?", line).group(1))
    card = client.get("/mirror/chapter/3").text
    row = re.search(r'<td class="table__text">After two straight losses</td>'
                    r'<td class="table__num">(.*?)</td>', card)
    assert row, "chapter 3 printed no count"
    chapter = int(re.sub(r"<[^>]+>|[\s,]", "", row.group(1)))
    hub = " ".join(re.sub(r"<[^>]+>", " ", client.get("/mirror").text).split())
    hub_said = {int(n.replace(",", "")) for n in
                re.findall(r"After two straight losses you opened ([\d,]+) trades?", hub)}
    assert chapter == 5 == total
    assert hub_said <= {5}


# ---------- Gate 3: the report pages' links land on the line ----------


def journal_links(html: str) -> list[str]:
    return [h for h in re.findall(r'href="([^"]*)"', html) if re.match(r"/journals/\d+", h)]


@pytest.mark.parametrize("path", ["/mirror/fact/worst-days", "/mirror/fact/run"])
def test_the_report_pages_journal_links_open_at_the_line(client, engine, path):
    links = journal_links(client.get(path).text)
    assert links, f"{path} links no Journal"
    for href in links:
        assert href.endswith(f"#{ANCHOR}"), href


def test_the_link_lands_on_an_anchor_the_day_page_holds(client, engine):
    ids = day_ids(engine)
    links = journal_links(client.get("/mirror/fact/worst-days").text)
    to_day_a = [h for h in links if h.startswith(f"/journals/{ids['2026-03-02']}")]
    assert to_day_a, links
    path, fragment = to_day_a[0].split("#", 1)
    page = client.get(path).text
    assert re.search(rf'id="{re.escape(fragment)}"', page), fragment
    assert fragment == ANCHOR
