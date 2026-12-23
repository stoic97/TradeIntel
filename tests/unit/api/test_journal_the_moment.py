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

The ruling on the ticket (comment 17755, 2 Dec, amends the D9 note) keeps the words and
changes what they count, so that they are true:
2. The time is the close of the day's first second loss in a row, the first moment chapter
   3's condition held that day.
3. N is every same-day trade he opened after that close.
4. The line shows only on days chapter 3's condition held: a day has the line exactly when
   chapter 3 counts at least one trade on it.
5. Tests for both shapes: loss, loss, win, win, win and loss, loss, win, loss, loss, win.

The record is made up, one instrument. The expected times and counts are worked by hand
from the trades below, typed before the first run:

  2026-03-02  09:20-09:30 -500 | 10:00-11:20 -300 | then four trades, each a loss:
              11:30, 11:50, 12:10, 12:30. The first two are the two straight losses; the
              second closed at 11:20. All four opened after 11:20, so N = 4. (Each also
              opened with the last two resolved trades both losses, so chapter 3 counts 4.)
  2026-03-03  win, win, loss: never two losses in a row. No line.
  2026-03-04  win, then losses closing 10:10 and 10:45, then one more trade at 11:00.
              Second loss closed at 10:45; one trade opened after it, so N = 1. (Chapter 3
              counts 1.)
  2026-03-05, 03-06, 03-09  a win then a loss: only one trade is resolved before the second
              entry, so neither is in the population. No line.
  2026-03-10  loss, loss, win, win, win (ruling shape 1), every trade 30 minutes apart,
              each lasting 10: 09:20-09:30 L, 10:00-10:10 L, 10:30-10:40 W, 11:00-11:10 W,
              11:30-11:40 W. The second loss closed at 10:10. Chapter 3 counts only the
              first win (its two latest resolved trades are the losses): 1. The trader
              opened 3 trades after 10:10, so N = 3: "closed at 10:10 ... 3 more trades".
              (The count before the ruling read "1 more trade", false.)
  2026-03-11  loss, loss, win, loss, loss, win (ruling shape 2), same spacing: 09:20 L,
              10:00 L, 10:30 W, 11:00 L, 11:30 L, 12:00 W. The second loss closed at 10:10.
              Chapter 3 counts the first win and the last win (after the second pair of
              losses): 2. He opened 4 trades after 10:10 (W, L, L, W), so N = 4: "closed at
              10:10 ... 4 more trades". (Before the ruling: "2 more trades", false.)
  2026-03-12  the same shape as 03-05, only so that 03-11 is a complete day with a Journal.
  Chapter 3's count for the record is 4 + 1 + 1 + 2 = 8, on the days 03-02, 03-04, 03-10
  and 03-11.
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

LINE_A = "Your second loss in a row closed at 11:20. After it: 4 trades."
LINE_C = "Your second loss in a row closed at 10:45. After it: 1 trade."
LINE_SHAPE_ONE = "Your second loss in a row closed at 10:10. After it: 3 trades."
LINE_SHAPE_TWO = "Your second loss in a row closed at 10:10. After it: 4 trades."
"""TICKET-1390 shapes the line as the gate's card: "Your second loss in a row closed at {time}",
then "Before it" and "After it", each a net and a count of trades. The counts are the ruling's
(comment 17755): every trade opened after the close, worked by hand in the docstring."""
ANCHOR = "the-moment"

# (day, entry, exit, net) in IST, written as the broker's file would give them.
MADE_UP = [
    ("2026-03-02", "09:20", "09:30", -500),
    ("2026-03-02", "10:00", "11:20", -300),
    ("2026-03-02", "11:30", "11:40", -200),
    ("2026-03-02", "11:50", "12:00", -200),
    ("2026-03-02", "12:10", "12:20", -200),
    ("2026-03-02", "12:30", "12:40", -200),
    ("2026-03-03", "09:20", "09:30", 400),
    ("2026-03-03", "10:00", "10:10", 300),
    ("2026-03-03", "10:30", "10:40", -100),
    ("2026-03-04", "09:20", "09:30", 200),
    ("2026-03-04", "10:00", "10:10", -400),
    ("2026-03-04", "10:30", "10:45", -400),
    ("2026-03-04", "11:00", "11:10", -100),
    ("2026-03-05", "09:30", "09:50", 100),
    ("2026-03-05", "10:30", "10:50", -1000),
    ("2026-03-06", "09:30", "09:50", 100),
    ("2026-03-06", "10:30", "10:50", -900),
    ("2026-03-09", "09:30", "09:50", 100),
    ("2026-03-09", "10:30", "10:50", -400),
    # Loss, loss, win, win, win.
    ("2026-03-10", "09:20", "09:30", -100),
    ("2026-03-10", "10:00", "10:10", -100),
    ("2026-03-10", "10:30", "10:40", 300),
    ("2026-03-10", "11:00", "11:10", 300),
    ("2026-03-10", "11:30", "11:40", 300),
    # Loss, loss, win, loss, loss, win.
    ("2026-03-11", "09:20", "09:30", -100),
    ("2026-03-11", "10:00", "10:10", -100),
    ("2026-03-11", "10:30", "10:40", 200),
    ("2026-03-11", "11:00", "11:10", -100),
    ("2026-03-11", "11:30", "11:40", -100),
    ("2026-03-11", "12:00", "12:10", 200),
    # The newest day has no Journal yet (a period must be complete), and a median of two
    # trades a day is what makes the Journals daily.
    ("2026-03-12", "09:30", "09:50", 100),
    ("2026-03-12", "10:30", "10:50", -100),
]


def _seed(sess) -> None:
    from services.production.accounts import auth

    trader = m.Trader(
        display_name="Made up",
        login_id="mm",
        password_hash=auth.hash_password(PASSWORD),
        created_at=datetime.now(UTC),
        development_data=True,
    )
    sess.add(trader)
    sess.flush()
    raw = m.RawFile(
        trader_id=trader.id,
        sha256="e" * 64,
        original_name="f.csv",
        size=1,
        stored_path="/tmp/f",
        uploaded_at=datetime.now(UTC),
    )
    sess.add(raw)
    sess.flush()
    imp = m.Import(
        trader_id=trader.id,
        raw_file_id=raw.id,
        source_account="A",
        adapter_id="dhan_tradebook_v1",
        adapter_version="1",
        filemap_version="1",
        code_version="fixturesha",
        outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
        rows_in=len(MADE_UP),
        rows_parsed=len(MADE_UP),
        rows_excluded=0,
        fees_available=False,
        version_no=1,
        trips_reconstructed=len(MADE_UP),
        density_default_unit="day",
        created_at=datetime.now(UTC),
    )
    sess.add(imp)
    sess.flush()
    for n, (day, entry, leave, net) in enumerate(MADE_UP, start=1):
        sess.add(
            m.Trip(
                import_id=imp.id,
                trip_id=f"x{n:02d}",
                trading_day=day,
                exchange="MCX",
                symbol="WIDGETOIL",
                segment="OPT",
                direction="LONG",
                entry_ts=datetime.fromisoformat(f"{day}T{entry}:00+05:30"),
                exit_ts=datetime.fromisoformat(f"{day}T{leave}:00+05:30"),
                quantity=100,
                entry_price=Decimal(100),
                exit_price=Decimal(100),
                gross=Decimal(net),
                fees=Decimal(0),
                net=Decimal(net),
                fees_available=False,
                risk_unit_source=s.RiskUnitSourceV1("declared_budget"),
            )
        )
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
        rows = sess.scalars(
            select(m.Journal).where(m.Journal.period_start == m.Journal.period_end)
        ).all()
        return {j.period_start: j.id for j in rows}


def _words(fragment: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", fragment).split())


def the_line(html: str) -> str | None:
    """The day's turn as its card says it: its heading and the count after it (TICKET-1390)."""
    found = re.search(
        rf'<section class="card jx-split" id="{ANCHOR}"[^>]*>(.*?)</section>', html, re.DOTALL
    )
    if not found:
        return None
    head = _words(re.search(r"<h2[^>]*>(.*?)</h2>", found.group(1), re.DOTALL).group(1))
    after = re.search(r"After it</p>.*?<p class=\"body-small\">(.*?)</p>", found.group(1), re.S)
    return f"{head}. After it: {_words(after.group(1))}."


def _day(client, journal_id: int) -> str:
    """The day with its result open: the turn shows once the taps are answered or skipped."""
    return client.get(f"/journals/{journal_id}?then=day").text


def record_of(engine) -> list[mx.Trip]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        return loader.load_for(sess, trader)[0]


# ---------- Gate 1 and 4: the line, in the gate's words, on the day that has the moment ----------


def condition_per_day(engine) -> dict[str, int]:
    """Chapter 3's count of each day's trades: the shared function's own answer."""
    record = record_of(engine)
    result = mx.two_straight_losses(mx.same_day_trips(record))
    by_id = {t.trip_id: t for t in record}
    per_day: dict[str, int] = {}
    for trip_id in result.condition_trip_ids:
        day = by_id[trip_id].trading_day
        per_day[day] = per_day.get(day, 0) + 1
    return per_day


def test_the_record_has_the_days_the_tests_assume(engine):
    """The control: the made-up days exist as day Journals, and chapter 3 counts the days the
    docstring says: 4, 1, and one then two on the two shapes of the ruling."""
    assert set(day_ids(engine)) == {
        "2026-03-02",
        "2026-03-03",
        "2026-03-04",
        "2026-03-05",
        "2026-03-06",
        "2026-03-09",
        "2026-03-10",
        "2026-03-11",
    }
    assert condition_per_day(engine) == {
        "2026-03-02": 4,
        "2026-03-04": 1,
        "2026-03-10": 1,
        "2026-03-11": 2,
    }


def test_a_day_with_two_losses_then_more_trades_names_the_moment(client, engine):
    html = _day(client, day_ids(engine)["2026-03-02"])
    assert the_line(html) == LINE_A


def test_the_line_carries_no_rupees_no_advice_and_no_cause(client, engine):
    """The heading and the count carry none; the card's two nets are the gate's (1390)."""
    line = the_line(_day(client, day_ids(engine)["2026-03-02"]))
    assert line is not None
    assert not re.search(r"Rs|₹|\d{3,}", line), line
    assert not re.search(
        r"\b(should|avoid|stop|try|consider|wait|must|because)\b", line, re.IGNORECASE
    )


def test_one_trade_after_the_second_loss_is_one_trade(client, engine):
    html = _day(client, day_ids(engine)["2026-03-04"])
    assert the_line(html) == LINE_C


# ---------- Gate 4: no line on a day without the condition (and not an empty one) ----------


# ---------- The ruling on the ticket (comment 17755): N is every trade opened after the close ----------


def test_loss_loss_win_win_win_says_three_trades_not_the_one_chapter_three_counts(client, engine):
    """Worked by hand (see the docstring): the second loss closed at 10:10 and three trades
    were opened after it, though chapter 3 counts only the first win."""
    assert condition_per_day(engine)["2026-03-10"] == 1
    html = _day(client, day_ids(engine)["2026-03-10"])
    assert the_line(html) == LINE_SHAPE_ONE


def test_loss_loss_win_loss_loss_win_says_four_trades_not_the_two_chapter_three_counts(
    client, engine
):
    """Worked by hand: closed at 10:10; after it he opened a win, two losses and a win, four
    trades, of which chapter 3 counts two."""
    assert condition_per_day(engine)["2026-03-11"] == 2
    html = _day(client, day_ids(engine)["2026-03-11"])
    assert the_line(html) == LINE_SHAPE_TWO


@pytest.mark.parametrize("day", ["2026-03-03", "2026-03-05", "2026-03-06", "2026-03-09"])
def test_a_day_without_the_condition_shows_no_line(client, engine, day):
    html = client.get(f"/journals/{day_ids(engine)[day]}").text + _day(client, day_ids(engine)[day])
    assert f'id="{ANCHOR}"' not in html
    assert "second loss in a row" not in html


# ---------- Gate 2: the line is chapter 3's count, from the same function ----------


def test_a_day_has_the_line_exactly_when_chapter_three_counts_a_trade_on_it(client, engine):
    want = set(condition_per_day(engine))
    shown = {
        day for day, journal_id in day_ids(engine).items() if the_line(_day(client, journal_id))
    }
    assert shown == want and shown, (shown, want)


def test_chapter_threes_figure_and_the_hubs_are_the_made_up_records_eight(client, engine):
    """Four, one, one and two, by hand, on the days that have the line."""
    card = client.get("/mirror/chapter/3").text
    row = re.search(
        r'<td class="table__text">After two straight losses</td>'
        r'<td class="table__num">(.*?)</td>',
        card,
    )
    assert row, "chapter 3 printed no count"
    chapter = int(re.sub(r"<[^>]+>|[\s,]", "", row.group(1)))
    hub = " ".join(re.sub(r"<[^>]+>", " ", client.get("/mirror").text).split())
    hub_said = {
        int(n.replace(",", ""))
        for n in re.findall(r"After two straight losses you opened ([\d,]+) trades?", hub)
    }
    assert chapter == 8 == sum(condition_per_day(engine).values())
    assert hub_said <= {8}


# ---------- Gate 3: the report pages' links land on the line ----------


@pytest.fixture()
def looked_back(monkeypatch):
    """TICKET-1405: the report pages link a day's Journal at its moment once he has looked back
    at it; a day with taps left opens Scope's day page (test_finding_links_journal). The links
    read here are the looked-back ones."""
    from services.production.api import journal_day

    monkeypatch.setattr(journal_day, "taps_left", lambda *args, **kwargs: 0)


def journal_links(html: str) -> list[str]:
    return [h for h in re.findall(r'href="([^"]*)"', html) if re.match(r"/journals/\d+", h)]


@pytest.mark.parametrize("path", ["/mirror/fact/worst-days", "/mirror/fact/run"])
def test_the_report_pages_journal_links_open_at_the_line(client, engine, looked_back, path):
    links = journal_links(client.get(path).text)
    assert links, f"{path} links no Journal"
    for href in links:
        assert href.endswith(f"#{ANCHOR}"), href


def test_the_link_lands_on_an_anchor_the_day_page_holds(client, engine, looked_back):
    ids = day_ids(engine)
    links = journal_links(client.get("/mirror/fact/worst-days").text)
    to_day_a = [h for h in links if h.startswith(f"/journals/{ids['2026-03-02']}")]
    assert to_day_a, links
    path, fragment = to_day_a[0].split("#", 1)
    page = client.get(path).text
    assert re.search(rf'id="{re.escape(fragment)}"', page), fragment
    assert fragment == ANCHOR


# ---------- TICKET-1206: the losing-run page's link lands on a line the day holds ----------


def test_the_run_pages_link_lands_on_the_line_the_day_page_holds(client, engine, looked_back):
    """UAT on gate 3 opened the run page's link with the line under the header bar. The
    stylesheet's half is in test_anchor_clears_the_header; this is the page's half: the run
    page links its day at #the-moment, and that day's page holds the id on the line itself."""
    links = journal_links(client.get("/mirror/fact/run").text)
    assert links, "the run page links no Journal"
    path, fragment = links[0].split("#", 1)
    assert fragment == ANCHOR
    page = client.get(path).text
    assert page.count(f'id="{ANCHOR}"') == 1  # on the day's first question until it opens (1390)
    opened = client.get(path + ("&" if "?" in path else "?") + "then=day").text
    assert opened.count(f'id="{ANCHOR}"') == 1
    assert the_line(opened) and "second loss in a row" in the_line(opened)
