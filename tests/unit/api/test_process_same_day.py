"""TICKET-1353: every trading figure on Your process reads same-day trades only.

The ruling of 23 Nov 2026 (TICKET-1026) keeps positions held past the day out of trading
figures. Rikk's rulings of 21 Dec 2026 on this ticket (comment 18914): the Journal's usual size
reads same-day trades too (Q1 a); the biggest drop stays one drop, found on every closed trade,
with only the trades counted inside and outside it same-day, said in one line under it (Q3 b).

Every trade here is made up and every figure is worked by hand in the comments.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlparse

import pytest

from services.production.api import home_habits as H
from services.production.api import process as P
from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.journal import periods as pd
from services.production.journal import prose
from services.production.journal import sections as sec
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.drawn_record import drawn_from, trip

D = Decimal

# Same-day, all 1 lot, each held an hour:
#   a 01 Apr +1000, b 02 Apr -100, c 03 Apr -200, d 06 Apr -300, e 07 Apr +200,
#   f 08 Apr +100, g 10 Apr +50, h 13 Apr -20.                       total +730
SAME = [
    trip("a", "2026-04-01T10:00", "2026-04-01T11:00", "1000"),
    trip("b", "2026-04-02T10:00", "2026-04-02T11:00", "-100"),
    trip("c", "2026-04-03T10:00", "2026-04-03T11:00", "-200"),
    trip("d", "2026-04-06T10:00", "2026-04-06T11:00", "-300"),
    trip("e", "2026-04-07T10:00", "2026-04-07T11:00", "200"),
    trip("f", "2026-04-08T10:00", "2026-04-08T11:00", "100"),
    trip("g", "2026-04-10T10:00", "2026-04-10T11:00", "50"),
    trip("h", "2026-04-13T10:00", "2026-04-13T11:00", "-20"),
]
# Held past the day:
#   L, a long-held loser, -5000: it would be the worst trade.
#   C, 3 lots, -400: closes 09 Apr, the last day of the biggest drop.
#   W, a long-held winner, +9000 in shares: it would move the average winner.
HELD = [
    trip("L", "2026-01-05T10:00", "2026-04-03T14:00", "-5000"),
    trip("C", "2026-03-02T10:00", "2026-04-09T14:00", "-400", lots=3),
    trip("W", "2025-05-05T10:00", "2026-04-20T14:00", "9000", option=False),
]
RECORD = SAME + HELD
SAME_IDS = frozenset("abcdefgh")
HELD_IDS = frozenset("LCW")

# The biggest drop, on every closed trade in exit order: 1000 (a, the high), 900, 700, L -4300,
# -4600, -4400, -4300, C -4700, -4650, -4670, W 4330. Lowest after the high is C's -4700 on
# 09 Apr: a drop of 5700 from 01 Apr to 09 Apr. On same-day trades alone it would be 600, to
# 06 Apr.
NOTE = "These are trades you closed the day you opened them."
HELD_LINE = "3 positions held past the day are not counted here."


def plain(markup) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", str(markup)))).strip()


def line(rows, key: str):
    return next(ln for row in rows for ln in row.lines if ln.key == key)


def row(rows, key: str):
    return next(r for r in rows if r.key == key)


def rows_of(trips, **kw):
    return P.build(P.Reading(trips, **kw))


def test_the_worst_trades_leave_the_held_loser_out():
    # Same-day losses: d 300, c 200, b 100, h 20. The worst three: 600. Best win a, 1000.
    ln = line(rows_of(RECORD), "worst")
    assert plain(ln.text) == "Your 3 worst trades lost ₹600, as much as your best 1 win made."
    assert ln.sets == {"worst": frozenset("bcd"), "best-wins": frozenset("a")}


def test_the_average_winner_is_not_moved_by_the_held_winner():
    # 30 same-day losses, 20 of 100 and 10 of 500; ten same-day wins of 300: the average winner
    # is 300, so 20 of 30 losses are smaller: 67 of 100. With a held +9000 in it the average is
    # (3000 + 9000) / 11 = 1090.9 and every loss would be smaller.
    many = (
        [trip(f"s{i}", "2026-03-02T10:00", "2026-03-02T11:00", "-100") for i in range(20)]
        + [trip(f"t{i}", "2026-03-03T10:00", "2026-03-03T11:00", "-500") for i in range(10)]
        + [trip(f"w{i}", "2026-03-04T10:00", "2026-03-04T11:00", "300") for i in range(10)]
    )
    ln = line(rows_of([*many, HELD[2]]), "small-losses")
    assert plain(ln.text) == "67 of 100 losses were smaller than your average winner."
    assert ln.sets["small-losses"] == frozenset(f"s{i}" for i in range(20))


def test_the_best_days_are_same_day_results():
    # 01 Apr 1000, 07 Apr 200, 08 Apr 100: 1300 of 730, 178 of 100.
    ln = line(rows_of(RECORD), "best-days")
    assert plain(ln.text) == "Your 3 best days made ₹1,300, 178 of 100 of your total."
    assert ln.sets["best-days"] == frozenset("aef")


def test_sizing_counts_no_held_position():
    sizes = line(rows_of(RECORD), "sizes")
    assert plain(sizes.text) == "At your usual size, 1 lot, 8 trades: too few for a rate."
    assert sizes.sets == {"usual": SAME_IDS}
    share = line(rows_of(RECORD), "usual-share")
    assert plain(share.text) == "8 trades in lots: too few for a rate."
    with pytest.raises(StopIteration):  # the only shares were held: nothing is "left out"
        line(rows_of(RECORD), "left-out")


def test_the_drop_is_found_on_every_trade_and_counts_same_day_trades():
    # Inside 01 to 09 Apr, same-day: a to f, 6 trades on 6 days. The rest: g, h. C (3 lots)
    # closes on the drop's last day and is in neither.
    drawdown = row(rows_of(RECORD), "drawdown")
    drop = drawdown.lines[0]
    assert plain(drop.text) == (
        "In your biggest drop, 01 Apr 2026 to 09 Apr 2026: 1 trade a day, 1 lot on average, "
        "6 trades: too few for a rate. The rest of your record: 1 trade a day, 1 lot on "
        "average, 2 trades: too few for a rate."
    )
    assert drop.sets == {"drop": frozenset("abcdef"), "rest": frozenset("gh")}
    assert NOTE in drawdown.notes


def test_the_drop_against_capital_is_the_same_one_drop():
    # 5700 of the 10,000 he told us: 57 of 100. The link opens the same-day trades inside.
    capital = line(rows_of(RECORD, capital=D(10000)), "capital")
    assert plain(capital.text) == "Your biggest drop was 57 of 100 of the capital you told us."
    assert capital.sets == {"drop": frozenset("abcdef")}


def test_with_nothing_held_the_drop_has_no_note_and_no_held_line():
    assert NOTE not in row(rows_of(SAME), "drawdown").notes
    assert hasattr(P, "held_line"), "no held line"
    assert P.held_line(P.Reading(SAME)) is None


def test_day_control_under_ten_losing_days_says_too_few():
    # TICKET-1360: same-day losing days b, c, d, h: 4, under the Journal's minimum of 10.
    ln = line(rows_of(RECORD), "day-control")
    assert plain(ln.text) == "4 losing days: too few for this line."
    assert ln.sets == {}


# Six more same-day losing days, 14 to 22 Apr, bring them to the minimum of 10 (TICKET-1360):
# 300, 200, 150, 150, 150, 150, 140, 130, 100, 20 down; the middle two are 150 and 150.
TEN_LOSING = RECORD + [
    trip(tid, f"2026-04-{dd}T10:00", f"2026-04-{dd}T11:00", net)
    for tid, dd, net in (
        ("i", "14", "-150"),
        ("j", "15", "-150"),
        ("k", "16", "-150"),
        ("m", "17", "-150"),
        ("n", "21", "-140"),
        ("p", "22", "-130"),
    )
]


def test_day_control_reads_same_day_results():
    # The usual losing day, 150. Down more than that: 03 Apr (c) and 06 Apr (d), and both
    # finished there; a day at 150 is not down more. The held loser's day is in neither.
    ln = line(rows_of(TEN_LOSING), "day-control")
    assert plain(ln.text) == (
        "Your usual losing day: −₹150. On 2 days you were down more than that at some point; "
        "on 2 of them you finished lower than that."
    )
    assert ln.sets == {"dipped": frozenset("cd"), "fell": frozenset("cd")}


def test_execution_and_market_leave_held_positions_out():
    figures = {t.trip_id: P.Bars("NIFTY", D(50), D(10), None) for t in RECORD}
    ranges = {("NIFTY", t.trading_day): D(100) for t in RECORD}
    rows = rows_of(RECORD, figures=figures, ranges=ranges)
    assert line(rows, "kept-NIFTY").sets["kept-NIFTY"] == SAME_IDS
    assert row(rows, "execution").notes == ()
    # 8 traded days with a same-day trade; the held positions opened on three more.
    assert plain(line(rows, "range-NIFTY").text) == (
        "In NIFTY: 8 days with the market's range: too few days."
    )


def test_the_held_positions_have_their_own_line():
    assert hasattr(P, "held_line"), "no held line"
    held = P.held_line(P.Reading(RECORD))
    assert plain(held.text) == HELD_LINE
    assert held.sets == {"held": HELD_IDS}
    one = P.held_line(P.Reading([*SAME, HELD[0]]))
    assert plain(one.text) == "1 position held past the day is not counted here."
    assert P.label("held") == "Held past the day"


def test_every_line_opens_exactly_the_trades_behind_it():
    figures = {t.trip_id: P.Bars("NIFTY", D(50), D(10), None) for t in RECORD}
    reading = P.Reading(RECORD, figures=figures)
    seen = set()
    for r in P.build(reading):
        for ln in r.lines:
            for key, ids in ln.sets.items():
                assert not ids & HELD_IDS, key
                assert P.members(RECORD, key, figures=figures) == ids, key
                seen.add(key)
                if not key.startswith("kept-"):  # kept needs stored figures on the list
                    query = {k: v[0] for k, v in parse_qs(urlparse(P.href(key)).query).items()}
                    listed = TL.listing("risk", SF.record_context(RECORD), query, {})
                    assert listed["shown"] == len(ids), key
    assert {"worst", "best-wins", "best-days", "usual", "drop", "rest", "months"} <= seen
    assert P.members(RECORD, "held") == HELD_IDS


def test_the_earlier_reading_reads_the_same_population():
    # Without b the same-day losses are d 300, c 200, h 20: 520. The held loser is in neither.
    earlier = [t for t in RECORD if t.trip_id != "b"]
    rows = P.build(P.Reading(RECORD), P.Reading(earlier))
    assert plain(line(rows, "worst").text).endswith("made. ₹600, was ₹520.")


def test_a_record_with_no_same_day_trade_has_no_trading_figure():
    rows = rows_of(HELD)
    assert row(rows, "sizing").empty == "No trades in lots."
    assert row(rows, "day-control").empty == "No losing days."
    # One drop, on every trade: L then C, 5400, from the start to C's day.
    assert plain(row(rows, "drawdown").lines[0].text) == (
        "In your biggest drop, 03 Apr 2026 to 09 Apr 2026: no trades. The rest of your record: "
        "no trades."
    )
    assert all(not ids for r in rows for ln in r.lines for ids in ln.sets.values())


def test_the_page_reads_same_day_trades(client, monkeypatch):
    page = drawn_from(client, monkeypatch, RECORD).get("/process")
    assert page.status_code == 200
    assert "Your 3 worst trades lost ₹600" in plain(page.text)


def test_homes_card_is_built_from_same_day_trades():
    # The rows Home's Your process draws from (home_habits.process_rows), not its markup, and
    # its Consistency row's one months figure.
    rows = H.process_rows(RECORD)
    assert plain(rows["risk"].lines[0].text) == (
        "Your 3 worst trades lost ₹600, as much as your best 1 win made."
    )
    assert plain(rows["sizing"].lines[0].text) == (
        "At your usual size, 1 lot, 8 trades: too few for a rate."
    )
    months = mx.months_made_money(RECORD)
    assert (months.made, months.of) == (1, 1)


def test_the_page_says_what_it_left_out_and_opens_it(client, monkeypatch):
    drawn = drawn_from(client, monkeypatch, RECORD)
    html = drawn.get("/process").text
    words = plain(html)
    assert "8 trades, counted row by row from your own file." in words
    assert HELD_LINE in words
    assert NOTE in words
    link = "/mirror/fact/risk/trades?line=held"
    assert f'href="{link}"' in html
    listed = drawn.get(link)
    assert listed.status_code == 200
    assert re.search(r'class="evidence__caption"><span class="num">3</span> of ', listed.text)
    assert "Held past the day" in listed.text


# The Journal's usual size (ruling Q1 a): 3 same-day trades at 1 lot, 4 held at 2 lots. Over
# every trade the lower middle of 1 1 1 2 2 2 2 is 2; over same-day trades it is 1.
SIZES = [
    trip("m", "2026-05-04T10:00", "2026-05-04T11:00", "10"),
    trip("n", "2026-05-05T10:00", "2026-05-05T11:00", "10"),
    trip("o", "2026-05-06T10:00", "2026-05-06T11:00", "10"),
    *(trip(f"k{i}", "2026-05-07T10:00", f"2026-05-1{i}T11:00", "10", lots=2) for i in range(4)),
]


def journal_facts(record, day: str) -> dict:
    periods = pd.periods_for(record, unit=s.JournalUnit.DAY, export_date="2026-12-31")
    period = next(p for p in periods if p.period_start == day)
    return sec.build(period, history=record, fees_available=False)


def test_the_journal_and_your_process_read_one_usual_size():
    facts = journal_facts(SIZES, "2026-05-04")
    assert facts["against_your_normal"]["lots_usually"] == "1"
    assert sec.with_history(facts, SIZES)["against_your_normal"]["lots_usually"] == "1"
    assert plain(line(rows_of(SIZES), "sizes").text).startswith("At your usual size, 1 lot,")


def test_with_no_same_day_option_trade_the_journal_states_no_usual_size():
    held_only = [t for t in SIZES if t.trip_id.startswith("k")]
    assert "usual" not in prose._against_normal(journal_facts(held_only, "2026-05-07"))


def test_homes_trader_strip_prints_the_same_usual_size():
    from services.production.api import home_progress as HP

    strip = HP.trader_id(SIZES)
    assert strip is not None
    chip = next(c for c in strip["chips"] if c["label"] == "usual size")
    assert chip["value"] == "1 lot"
