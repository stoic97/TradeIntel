"""A declared day limit, and the three counts either side of it (TICKET-974).

Once a trader has declared a day limit, /budget shows three counts from trades that happened:
how many days went past it, what those days ended at, and what the trades after the line came
to. Never a replay: nothing says what he would have kept, and no word on the page says saved,
avoided or kept. The words are signed (D9, 30 Nov and 4 Dec 2026).

The rulings (25 Nov 2026) the fixture is worked from:
  - a day is measured on its NET; "past" is strict, a day that ends exactly on the limit is not;
  - realised trades only (an open position is not a trade here);
  - the trading day is the ENTRY date (definitions_v1 section 1);
  - the limit in force is the one declared at that trading day (section 5);
  - a declaration counts only from its declared day, never before it: trades before are not
    counted and not shown as "would have".
"The part after the line": in exit order, the day's running net first falls past the limit at
one trade; the trades that close after it are the part after the line.

The days are in Sep 2024, before the charge table starts (1 Oct 2024): those trades are not priced
and stay gross, so every figure below is the gross move worked by hand.

Synthetic tradebook, worked by hand (every pair is one single-leg trade, net = price move x 100).
Limit Rs 1,000, declared on 12 Sep 2024:

    10 Sep  -1500                                        before the declaration: not counted
    12 Sep  -400, -700 (running -1100: past), +200, -400  day -1300  PAST   after the line -200
    13 Sep  -400, -600                                   day -1000  exactly on it: not past
    16 Sep  +500                                         day  +500
    17 Sep  -1200 (past mid-day), +300                   day  -900  recovered: not past
    18 Sep  -500, -700 (running -1200), -300, and one
            fill never closed (open: ignored)            day -1500  PAST   after the line -300

Counted days: 12, 13, 16, 17, 18. Past: 12 Sep and 18 Sep. Two days. Ended at -1300 + -1500 =
-2800 between them. After the line: -200 + -300 = -500.

A second limit of Rs 1,500 declared on 18 Sep leaves 12 Sep on Rs 1,000 and puts 18 Sep on
Rs 1,500, which -1500 does not go past: one day, -1300, after the line -200.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from services.production.accounts import day_limit as dl
from services.production.api.routes_budget import _today
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import CSRF, DUPES, upload

ROWS = [
    ("2024-09-10", "09:30:00", 5000, "BUY", "20.00"), ("2024-09-10", "10:00:00", 5000, "SELL", "5.00"),
    ("2024-09-12", "09:30:00", 5101, "BUY", "10.00"), ("2024-09-12", "10:00:00", 5101, "SELL", "6.00"),
    ("2024-09-12", "10:30:00", 5102, "BUY", "8.00"), ("2024-09-12", "11:00:00", 5102, "SELL", "1.00"),
    ("2024-09-12", "11:30:00", 5103, "BUY", "3.00"), ("2024-09-12", "12:00:00", 5103, "SELL", "5.00"),
    ("2024-09-12", "12:30:00", 5104, "SELL", "10.00"), ("2024-09-12", "13:00:00", 5104, "BUY", "14.00"),
    ("2024-09-13", "09:30:00", 5201, "BUY", "9.00"), ("2024-09-13", "10:00:00", 5201, "SELL", "5.00"),
    ("2024-09-13", "10:30:00", 5202, "BUY", "8.00"), ("2024-09-13", "11:00:00", 5202, "SELL", "2.00"),
    ("2024-09-16", "09:30:00", 5301, "BUY", "5.00"), ("2024-09-16", "10:00:00", 5301, "SELL", "10.00"),
    ("2024-09-17", "09:30:00", 5401, "BUY", "14.00"), ("2024-09-17", "10:00:00", 5401, "SELL", "2.00"),
    ("2024-09-17", "10:30:00", 5402, "BUY", "6.00"), ("2024-09-17", "11:00:00", 5402, "SELL", "9.00"),
    ("2024-09-18", "09:30:00", 5501, "BUY", "10.00"), ("2024-09-18", "10:00:00", 5501, "SELL", "5.00"),
    ("2024-09-18", "10:30:00", 5502, "BUY", "9.00"), ("2024-09-18", "11:00:00", 5502, "SELL", "2.00"),
    ("2024-09-18", "11:30:00", 5503, "BUY", "6.00"), ("2024-09-18", "12:00:00", 5503, "SELL", "3.00"),
    ("2024-09-18", "14:00:00", 5504, "BUY", "4.00"),  # never closed: an open position
]


def tradebook(rows=ROWS) -> bytes:
    header = (DUPES / "clean.csv").read_text().splitlines()[0]
    lines = [
        f"{day},{time},WIDGETOIL 19 NOV {strike} CALL,{side},INTRADAY,MCX,Commodity,100,"
        f"{price},{Decimal(price) * 100:.2f},Traded"
        for day, time, strike, side, price in rows
    ]
    return ("\n".join([header, *lines]) + "\n").encode()


def text(html: str) -> str:
    words = " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").split())
    return re.sub(r" ([.,])", r"\1", words)  # a closing tag before a full stop is no space on the page


def section(html: str) -> str:
    """The day-limit block of /budget, as words. Missing is an empty string, which fails."""
    found = re.search(r'<section[^>]*id="day-limit".*?</section>', html, re.DOTALL)
    return text(found.group(0)) if found else ""


def declare(engine, amount: str, day: str, at: str = "03:30") -> None:
    """A declaration made on `day` at `at` UTC (default 09:00 India time, before every first
    trade in the fixture, which opens at 09:30 India time), counted from that day."""
    model = getattr(m, "DayLimitDeclaration", None)
    assert model is not None, "there is no day-limit declaration to store yet"
    year, month, dom = (int(p) for p in day.split("-"))
    hour, minute = (int(p) for p in at.split(":"))
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(model(trader_id=trader.id, value=Decimal(amount), effective_from=day,
                       declared_at=datetime(year, month, dom, hour, minute, tzinfo=UTC)))
        sess.commit()


@pytest.fixture()
def loaded(client):
    assert upload(client, content=tradebook()).status_code == 303
    return client


@pytest.fixture()
def limited(loaded, engine):
    declare(engine, "1000", "2024-09-12")
    return loaded


# ---------- gate 3: the three counts, from the fixture worked by hand ----------


def test_the_three_counts_read_off_the_trades_that_happened(limited):
    block = section(limited.get("/budget").text)
    assert "2 days went past your day limit." in block
    assert "Those days ended at −₹2,800 between them." in block
    assert "The trades after the line came to −₹500." in block


def test_the_page_says_where_the_counting_starts(limited):
    assert "Set on 12 Sep 2024. A day counts only if the limit was set before that day's first trade." in section(limited.get("/budget").text)


def test_a_day_that_ends_exactly_on_the_limit_is_not_past_it(limited):
    # 13 Sep ends at -1000. If it were counted the page would read 3 days.
    assert "3 days went past" not in section(limited.get("/budget").text)


def test_a_day_that_fell_past_it_and_came_back_is_not_counted(limited):
    # 17 Sep touched -1200 and ended at -900: the day is measured on its net.
    assert "3 days went past" not in section(limited.get("/budget").text)
    assert "−₹3,700" not in section(limited.get("/budget").text)


def test_trades_before_the_declared_day_are_not_counted_or_shown(limited):
    block = section(limited.get("/budget").text)
    assert "10 Sep" not in block
    assert "−₹1,500" not in block  # 10 Sep's day, which no limit covered


def test_the_open_position_is_not_a_trade_here(limited, engine):
    with make_session(engine) as sess:
        assert len(sess.scalars(select(m.OpenPosition)).all()) == 1
    assert "−₹500." in section(limited.get("/budget").text)  # 18 Sep's after-the-line, unchanged


def test_the_limit_in_force_is_the_one_declared_at_that_trading_day(limited, engine):
    declare(engine, "1500", "2024-09-18")
    block = section(limited.get("/budget").text)
    assert "1 day went past your day limit." in block
    assert "That day ended at −₹1,300" in block
    assert "Those days ended at" not in block
    assert "The trades after the line came to −₹200." in block
    assert "Set on 18 Sep 2024." in block  # the declaration in force, the later one


def test_the_set_on_line_names_the_declaration_in_force_not_the_first_ever(limited, engine):
    declare(engine, "1500", "2024-09-18")
    block = section(limited.get("/budget").text)
    assert "Set on 18 Sep 2024." in block
    assert "Set on 12 Sep 2024." not in block


def test_one_day_past_reads_that_day_ended_at_not_the_plural(limited, engine):
    declare(engine, "1500", "2024-09-18")  # leaves 12 Sep as the only day past
    block = section(limited.get("/budget").text)
    assert "1 day went past your day limit." in block
    assert "That day ended at" in block
    assert "between them" not in block
    assert "Those days ended at" not in block


def test_two_or_more_days_past_keep_the_plural(limited):
    block = section(limited.get("/budget").text)
    assert "2 days went past your day limit." in block
    assert "Those days ended at" in block
    assert "between them" in block


# ---------- a limit applies to a day only if it was set before that day's first entry ----------
# The fixture's first trade each day opens at 09:30 India time (04:00 UTC). 13:30 UTC is 19:00
# India time, the evening of the same day.


def test_a_limit_set_in_the_evening_does_not_count_that_day(loaded, engine):
    declare(engine, "1000", "2024-09-12", at="13:30")
    block = section(loaded.get("/budget").text)
    # 12 Sep began before the limit existed: not counted. 13, 16, 17, 18 Sep are.
    assert "4 days counted" in block
    assert "1 day went past your day limit." in block
    assert "That day ended at −₹1,500" in block


def test_a_limit_set_before_the_days_first_entry_counts_that_day(loaded, engine):
    declare(engine, "1000", "2024-09-12", at="03:30")
    block = section(loaded.get("/budget").text)
    assert "5 days counted" in block
    assert "2 days went past your day limit." in block


def test_raising_the_limit_the_same_evening_does_not_recount_a_day_already_past(loaded, engine):
    declare(engine, "1000", "2024-09-12", at="03:30")
    declare(engine, "5000", "2024-09-12", at="13:30")
    block = section(loaded.get("/budget").text)
    # 12 Sep stays against Rs 1,000 and is past; 18 Sep is against Rs 5,000 and is not.
    assert "1 day went past your day limit." in block
    assert "That day ended at −₹1,300" in block


# A day's first entry is the earliest entry of ANYTHING entered that day, an open position too
# (the seat's rule: "counted or not"). The limit is declared on 12 Sep at 09:10 India time
# (03:40 UTC); that day's closed trades open at 09:30, and this position, never closed, was
# entered at 09:05, before the limit existed.
OPEN_BEFORE_THE_LIMIT = ("2024-09-12", "09:05:00", 5505, "BUY", "4.00")


def test_an_open_position_entered_before_the_limit_stops_that_day_counting(client, engine):
    assert upload(client, content=tradebook([*ROWS, OPEN_BEFORE_THE_LIMIT])).status_code == 303
    declare(engine, "1000", "2024-09-12", at="03:40")
    block = section(client.get("/budget").text)
    # 12 Sep began at 09:05, before the limit existed: not counted, though its closed trades
    # all began after it. 13, 16, 17 and 18 Sep are; 18 Sep is the one day past (-1500).
    assert "4 days counted" in block
    assert "1 day went past your day limit." in block
    assert "That day ended at −₹1,500" in block
    assert "The trades after the line came to −₹300." in block


def test_a_refused_row_before_the_limit_is_not_a_trade_so_it_does_not_stop_that_day_counting(client, engine):
    # A cancelled order is a row the file refuses: not a trade on his record, so it is not a
    # day's first entry. Same file as the fixture plus one cancelled buy at 09:05 on 12 Sep, with
    # the limit set at 09:10 that day. Were the row counted, 12 Sep would begin before the limit
    # and drop out ("4 days counted"); it is not, so all five days count and two went past.
    cancelled = ("2024-09-12,09:05:00,WIDGETOIL 19 NOV 5506 CALL,BUY,INTRADAY,MCX,Commodity,100,"
                 "4.00,400.00,Cancelled")
    body = tradebook().decode().replace("2024-09-13,", cancelled + "\n2024-09-13,", 1)
    assert upload(client, content=body.encode()).status_code == 303
    declare(engine, "1000", "2024-09-12", at="03:40")
    block = section(client.get("/budget").text)
    assert "5 days counted" in block
    assert "2 days went past your day limit." in block


def test_an_open_position_entered_after_the_limit_changes_nothing(loaded, engine):
    # the fixture's own open position opens at 14:00, after every closed trade that day
    declare(engine, "1000", "2024-09-12", at="03:40")
    block = section(loaded.get("/budget").text)
    assert "5 days counted" in block
    assert "2 days went past your day limit." in block


def test_with_no_entry_time_the_declarations_own_date_is_not_counted():
    from services.production.accounts import day_limit as dl

    decl = m.DayLimitDeclaration(
        id=1, trader_id=1, value=Decimal(1000), effective_from="2024-09-12",
        declared_at=datetime(2024, 9, 12, 3, 30, tzinfo=UTC),
    )
    assert dl.in_force([decl], "2024-09-12", None) is None
    assert dl.in_force([decl], "2024-09-13", None) is decl


# ---------- the states: never a zero ----------


def test_with_no_limit_each_count_says_why_it_has_no_figure(loaded):
    block = section(loaded.get("/budget").text)
    assert "No day limit is set" in block
    assert not re.search(r"(?<![\d,.])0 days|₹0\b", block)
    assert "went past your day limit" not in block
    assert "Set on" not in block


def test_a_limit_with_no_day_counted_yet_says_so(loaded, engine):
    declare(engine, "1000", "2024-09-19")
    block = section(loaded.get("/budget").text)
    assert "No trading day on or after 19 Sep 2024 is in your file yet" in block
    assert "Set on 19 Sep 2024. A day counts only if the limit was set before that day's first trade." in block
    assert not re.search(r"(?<![\d,.])0 days|₹0\b", block)


def test_the_form_hint_gives_the_rule_and_not_the_old_one(loaded):
    # No limit is declared, so the only place the rule can be read is the form's own hint.
    block = section(loaded.get("/budget").text)
    assert "It counts from the day you record it" not in block
    assert "never from an earlier one" not in block
    assert "A day counts only if the limit was set before that day's first trade." in block


def only_days(*days):
    return [r for r in ROWS if r[0] in days]


def test_a_limit_set_that_evening_does_not_say_the_day_is_not_in_the_file(client, engine):
    # 12 Sep IS in the file; it began before the limit was set, so it is not counted. The page
    # must not say there is no trading day on or after the limit's date.
    assert upload(client, content=tradebook(only_days("2024-09-12"))).status_code == 303
    declare(engine, "1000", "2024-09-12", at="13:30")
    block = section(client.get("/budget").text)
    assert "No trading day" not in block
    assert "is in your file yet" not in block
    assert "Set on 12 Sep 2024. A day counts only if the limit was set before that day's first trade." in block
    assert "Days past your day limit: not counted yet." in block
    assert "days counted" not in block and "day counted" not in block
    assert not re.search(r"(?<![\d,.])0 days|₹0\b", block)


def test_a_day_past_with_no_trade_after_the_line_does_not_say_zero_rupees(client, engine):
    # 18 Sep: one trade, -1500, which is the line itself. Nothing closed after it.
    assert upload(client, content=tradebook([
        ("2024-09-18", "09:30:00", 5501, "BUY", "20.00"), ("2024-09-18", "10:00:00", 5501, "SELL", "5.00"),
    ])).status_code == 303
    declare(engine, "1000", "2024-09-12")
    block = section(client.get("/budget").text)
    assert "1 day went past your day limit." in block
    assert "That day ended at −₹1,500" in block
    assert "The trades after the line came to" not in block
    assert not re.search(r"(?<![\d,.])0 days|₹0\b", block)


def test_trades_after_the_line_that_net_to_nothing_still_say_what_they_came_to(client, engine):
    # -1500 is the line; +300 and -300 close after it and net to nothing: two trades, true.
    assert upload(client, content=tradebook([
        ("2024-09-18", "09:30:00", 5501, "BUY", "20.00"), ("2024-09-18", "10:00:00", 5501, "SELL", "5.00"),
        ("2024-09-18", "10:30:00", 5502, "BUY", "5.00"), ("2024-09-18", "11:00:00", 5502, "SELL", "8.00"),
        ("2024-09-18", "11:30:00", 5503, "BUY", "8.00"), ("2024-09-18", "12:00:00", 5503, "SELL", "5.00"),
    ])).status_code == 303
    declare(engine, "1000", "2024-09-12")
    block = section(client.get("/budget").text)
    assert "The trades after the line came to ₹0" in block


def test_a_limit_with_days_counted_and_none_past_says_no_day(loaded, engine):
    declare(engine, "5000", "2024-09-12")
    block = section(loaded.get("/budget").text)
    assert "No day went past your day limit." in block
    assert not re.search(r"(?<![\d,.])0 days|₹0\b", block)


# ---------- the rupee figures carry the page's gross marking; the counted figures open their trades ----------

GROSS = "Your export has no charges column, so these losses are gross — before brokerage and taxes."


def test_with_no_charges_in_the_file_the_day_limit_rupee_figures_are_marked_gross(limited):
    # the fixture's file has no charges column (definitions section 2): same words as the page's
    # other losses, said inside the day-limit block, where the rupee figures are
    assert GROSS in section(limited.get("/budget").text)


def test_with_charges_in_the_file_the_block_does_not_say_gross(limited, engine):
    with engine.begin() as conn:  # core, not the ORM: imports are insert-only
        conn.execute(update(m.Import.__table__).values(fees_available=True))
    assert "gross" not in section(limited.get("/budget").text).lower()


def test_where_main_calculated_the_charges_the_block_does_not_say_gross(client, engine):
    # TICKET-1111 retires the gross wording where it calculated the charges (a trade on or after
    # 1 Oct 2024, which the table prices). The day-limit block follows the page's other losses.
    rows = [("2026-10-16", "09:30:00", 5201, "BUY", "16.00"), ("2026-10-16", "10:00:00", 5201, "SELL", "5.00")]  # -1100, past
    assert upload(client, content=tradebook(rows)).status_code == 303
    declare(engine, "1000", "2026-10-15")
    with make_session(engine) as sess:
        assert any(c.source == "calculated" for c in sess.scalars(select(m.TripCharge))), "not priced"
    assert "gross" not in section(client.get("/budget").text).lower()


def figure_links(html: str) -> list[str]:
    block = re.search(r'<section[^>]*id="day-limit".*?</section>', html, re.DOTALL).group(0)
    return re.findall(r'<a class="figure-link[^"]*" href="([^"]+)"', block)


def test_the_counted_figures_open_their_trades(limited):
    links = figure_links(limited.get("/budget").text)
    # the count of days and what they ended at open the trades of the days past; the figure
    # after the line opens the trades that closed after it
    assert links.count("/mirror/fact/risk/trades?limit=days") == 2
    assert links.count("/mirror/fact/risk/trades?limit=after") == 1


def counted_trades(engine, **query):
    from services.production.api import scope_facts as SF
    from services.production.api import trade_list as TL
    from services.production.mirror import loader

    with make_session(engine) as sess:
        trips, _ = loader.load_for(sess, sess.scalars(select(m.Trader)).one())
    return TL.listing("risk", SF.record_context(trips), query, {})["shown"]


def test_the_link_for_the_days_opens_every_trade_of_the_days_past(limited, engine):
    # 12 Sep has four trades, 18 Sep three; the open position is not a trade
    assert counted_trades(engine, limit="days") == 7


def test_the_link_for_the_line_opens_only_the_trades_that_closed_after_it(limited, engine):
    # 12 Sep: +200 and -400 after the line; 18 Sep: -300
    assert counted_trades(engine, limit="after") == 3


def test_the_links_work_on_the_page(limited):
    assert limited.get("/mirror/fact/risk/trades?limit=days").status_code == 200
    assert limited.get("/mirror/fact/risk/trades?limit=after").status_code == 200


def test_no_day_past_means_nothing_to_open(loaded, engine):
    declare(engine, "5000", "2024-09-12")
    assert figure_links(loaded.get("/budget").text) == []


# ---------- gate 2: declared and stored, with its history ----------


def post_limit(client, value, **extra):
    token = CSRF.search(client.get("/budget").text).group(1)
    return client.post("/budget/day-limit", data={"value": value, "csrf_token": token, **extra},
                       follow_redirects=False)


def rows(engine):
    model = getattr(m, "DayLimitDeclaration", None)
    assert model is not None, "there is no day-limit declaration to store yet"
    with make_session(engine) as sess:
        return sess.scalars(select(model).order_by(model.id)).all()


def test_a_day_limit_can_be_declared_and_is_stored(loaded, engine):
    assert post_limit(loaded, "1000").status_code == 303
    [row] = rows(engine)
    assert row.value == Decimal(1000)
    assert row.effective_from == _today().isoformat()
    assert row.declared_at.date() >= datetime.now(UTC).date()


def test_it_can_never_take_an_effective_date_before_the_day_it_was_declared(loaded, engine):
    post_limit(loaded, "1000", effective_from="2024-09-05")
    [row] = rows(engine)
    assert row.effective_from == _today().isoformat()


def test_a_new_limit_is_a_new_line_and_the_old_one_stays(loaded, engine):
    post_limit(loaded, "1000")
    post_limit(loaded, "2000")
    assert [r.value for r in rows(engine)] == [Decimal(1000), Decimal(2000)]
    assert "Nothing here is overwritten" in text(loaded.get("/budget").text)


@pytest.mark.parametrize("bad", ["abc", "0", "-5", ""])
def test_a_number_that_is_not_one_above_zero_is_refused(loaded, engine, bad):
    assert post_limit(loaded, bad).status_code == 400
    assert rows(engine) == []


def test_declaring_needs_the_form_token(loaded, engine):
    assert loaded.post("/budget/day-limit", data={"value": "1000"}).status_code == 403
    assert rows(engine) == []


def test_the_form_works_with_no_script(loaded):
    html = loaded.get("/budget").text
    assert re.search(r'<form[^>]*method="post"[^>]*action="/budget/day-limit"', html)


# ---------- never a replay ----------

REPLAY = ("saved", "avoided", "kept", "would have", "if you had", "stopped", "had you")


def test_no_word_of_a_replay_anywhere_in_the_day_limit_block(loaded, limited):
    block = section(limited.get("/budget").text).lower()
    assert block, "the day-limit block is on the page"
    assert not [w for w in REPLAY if w in block]


def test_no_replay_words_in_the_no_limit_state_either(loaded):
    block = section(loaded.get("/budget").text).lower()
    assert block, "the day-limit block is on the page"
    assert not [w for w in REPLAY if w in block]


# ---------- boundaries, pinned (round 4) ----------
# Each is worked by hand in its comment. The limit is Rs 1,000 unless a test says otherwise.

IST = ZoneInfo("Asia/Kolkata")


def limited_trip(tid: str, opened: str, closed: str, net: str, limit: str | None = "1000") -> mx.Trip:
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    return mx.Trip(
        trip_id=tid, symbol="WIDGETOIL", trading_day=entry.date().isoformat(), entry_ts=entry,
        exit_ts=leave, holding_seconds=int((leave - entry).total_seconds()), net=Decimal(net), lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID, is_option=True,
        day_limit=Decimal(limit) if limit is not None else None,
    )


def test_a_day_ending_exactly_on_the_limit_is_not_past_and_one_paisa_over_is():
    # -600 and -400 end the day at exactly -1000: not past. -1000.01 is.
    on = [limited_trip("a", "2024-09-13T09:30", "2024-09-13T10:00", "-600"),
          limited_trip("b", "2024-09-13T10:30", "2024-09-13T11:00", "-400")]
    over = [limited_trip("a", "2024-09-13T09:30", "2024-09-13T10:00", "-600"),
            limited_trip("b", "2024-09-13T10:30", "2024-09-13T11:00", "-400.01")]
    assert mx.day_limit_counts(on).past == 0
    assert mx.day_limit_counts(over).past == 1


def test_the_line_is_the_trade_that_goes_past_not_the_one_that_reaches_the_limit():
    # running -600, -1000 (on the limit: not past), -1100 (past). The third is the line, so
    # nothing closed after it. If >= were read as >, the second would be the line and c after it.
    day = [limited_trip("a", "2024-09-13T09:30", "2024-09-13T10:00", "-600"),
           limited_trip("b", "2024-09-13T10:30", "2024-09-13T11:00", "-400"),
           limited_trip("c", "2024-09-13T11:30", "2024-09-13T12:00", "-100")]
    counts = mx.day_limit_counts(day)
    assert (counts.past, counts.after_ids, counts.after_the_line) == (1, [], Decimal(0))


def decl(declared_at: datetime, day: str = "2024-09-12", id: int = 1) -> m.DayLimitDeclaration:
    return m.DayLimitDeclaration(id=id, trader_id=1, value=Decimal(1000), effective_from=day,
                                 declared_at=declared_at)


def test_a_declaration_made_at_the_very_moment_of_the_first_entry_does_not_apply():
    first = datetime(2024, 9, 12, 9, 30, tzinfo=IST)
    at_it = decl(first.astimezone(UTC))
    just_before = decl(at_it.declared_at - timedelta(microseconds=1))
    assert dl.in_force([at_it], "2024-09-12", first) is None
    assert dl.in_force([just_before], "2024-09-12", first) is just_before


def test_two_trips_at_one_first_moment_give_the_same_first_entry_in_any_order():
    at = "2024-09-12T09:30"
    a = limited_trip("a", at, "2024-09-12T10:00", "-100")
    b = limited_trip("b", at, "2024-09-12T10:30", "-100")
    forward = loader.first_entries([a, b], [])
    backward = loader.first_entries([b, a], [])
    assert forward == backward == {"2024-09-12": a.entry_ts}


def test_an_open_position_at_the_same_moment_as_a_trip_changes_nothing():
    at = datetime(2024, 9, 12, 9, 30, tzinfo=IST)
    a = limited_trip("a", "2024-09-12T09:30", "2024-09-12T10:00", "-100")
    assert loader.first_entries([a], [("2024-09-12", at)]) == {"2024-09-12": at}


def test_an_earlier_open_position_moves_the_first_entry_and_a_later_one_does_not():
    a = limited_trip("a", "2024-09-12T09:30", "2024-09-12T10:00", "-100")
    early = datetime(2024, 9, 12, 9, 5, tzinfo=IST)
    late = datetime(2024, 9, 12, 14, 0, tzinfo=IST)
    assert loader.first_entries([a], [("2024-09-12", early)])["2024-09-12"] == early
    assert loader.first_entries([a], [("2024-09-12", late)])["2024-09-12"] == a.entry_ts


def test_the_counts_do_not_depend_on_the_order_trips_arrive_in():
    # Two trades close at the same minute: the tie is broken by trip id, so either input order
    # gives one answer, the same line and the same part after it.
    day = [limited_trip("a", "2024-09-13T09:30", "2024-09-13T10:00", "-700"),
           limited_trip("b", "2024-09-13T09:31", "2024-09-13T10:00", "-700"),
           limited_trip("c", "2024-09-13T10:30", "2024-09-13T11:00", "+100")]
    assert mx.day_limit_counts(day) == mx.day_limit_counts(list(reversed(day)))
    # sorted by (exit, id): a -700, b -1400 (the line), c after it
    assert mx.day_limit_counts(day).after_ids == ["c"]
