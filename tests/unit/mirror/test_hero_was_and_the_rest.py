"""TICKET-1261: "was" compares like with like, and "k of n measured" says why the rest weren't.

Gate 1. A number to remember whose subject can change between readings (the costliest hour or
slot, the longest run, the busiest day, the days with the most trades) prints "was" with the
earlier subject when it differs: "was 10:00 in WIDGETOIL options, -Rs 13,250". When the subject
is the same it prints a bare "was -Rs X", as before.

Gate 2. On the bar-based blocks (1251), when some trades weren't measured, the block says so
under its meter: "the other N had no minute prices" when that is every one's stored reason, and
otherwise the page's own reasons with their counts. When every trade was measured, nothing.

Gate 3. No figure changes and no new calculation: the subject is the label each number already
prints, and the reasons are the ones the fact pages already count.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades, 1 to 10 Sep 2026. Counted by hand from the JSON:

    by the hour each was opened (IST)
        09:00  14 trades  -6,850   t01 t04 t05 t10 t11 t14 t15 t19 t20 t21 t22 t27 t31 t37
        10:00  21 trades  -13,250  t02 t06 t07 t12 t13 t16 t17 t18 t23-t26 t28-t30 t32-t34
                                   t38-t40
        11:00   4 trades  -3,900   12:00  1 trade  -1,000 (both under five: hatched)
    by day
        02 Sep  6 trades  -8,000   t04-t09
        07 Sep  8 trades  -12,000  t19-t26 (the busiest day)
        09 Sep  6 trades  -1,000   t31-t36

A second reading without the twenty-one 10:00 trades: the costliest hour is 09:00, -6,850; it
was 10:00, -13,250, so "was" names 10:00. A second reading without t19-t22 (four of 07 Sep's
trades) and t04 (02 Sep): 07 Sep keeps 4 and 02 Sep 5, so the busiest day is 09 Sep with 6,
-1,000; it was 07 Sep 2026, -12,000.

The stored bar figures are made up as the bar-figure job writes them: every trade measured,
except four winners, t01 t07 t16 t27, stored with the job's "no market data" reason (and the
minute-before reading's "no series" reason). So 4 trades weren't measured, all for want of
minute prices; all 32 losers are still measured, so "After you closed" keeps its 30. Mixed:
t01 and t07 with no market data, t16 and t27 with no single direction -> "2 + 2", each named.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import select

from services.production.api import heroes as H
from services.production.db import models as m
from services.production.db.session import make_session

D = Decimal
IST = timezone(timedelta(hours=5, minutes=30))
NO_SERIES_JOB = "no market data for this underlying"  # bar_figures.NO_SERIES, as stored
NO_SERIES_PRIOR = "no series for the underlying"  # prior_minute.Reason.NO_SERIES, as stored
NO_DIRECTION_JOB = "no single direction: its legs pull both ways"  # bar_figures.NO_DIRECTION
UNMEASURED = ("t01", "t07", "t16", "t27")  # four of the winners: the 32 losers stay measured
TEN = {
    *("t02", "t06", "t07", "t12", "t13", "t16", "t17", "t18"),
    *("t23", "t24", "t25", "t26", "t28", "t29", "t30"),
    *("t32", "t33", "t34", "t38", "t39", "t40"),
}


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;)])", r"\1", said).replace("( ", "(")


def section(html: str, marker: str) -> str:
    """The element that opens at `marker` (an attribute), up to its matching close tag."""
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth, i = 0, start
    for mt in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if mt.group(1) else 1
        if depth == 0:
            i = start + mt.end()
            break
    return html[start:i]


def remembered(client, hero: str) -> list[str]:
    part = section(client.get(f"/scope/hero/{hero}").text, 'data-hero-part="remember"')
    return [
        text(li) for li in re.findall(r"<li class=\"hero-remember__item\">.*?</li>", part, re.S)
    ]


def item(items: list[str], label: str) -> str:
    got = [i for i in items if i.startswith(label)]
    assert len(got) == 1, (label, items)
    return got[0]


def read_again(engine, mark: str, left_out: set[str]) -> None:
    """A second reading of the same made-up record, as a new import, without `left_out`."""
    with make_session(engine) as sess:
        first = sess.scalars(select(m.Import)).one()
        raw = sess.get(m.RawFile, first.raw_file_id)
        cols = lambda row: {  # noqa: E731
            c.name: getattr(row, c.name) for c in row.__table__.columns if c.name != "id"
        }
        new_raw = m.RawFile(**{**cols(raw), "sha256": mark * 64})
        sess.add(new_raw)
        sess.flush()
        again = m.Import(
            **{**cols(first), "raw_file_id": new_raw.id, "created_at": datetime.now(UTC)}
        )
        sess.add(again)
        sess.flush()
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == first.id)).all():
            if t.trip_id not in left_out:
                sess.add(m.Trip(**{**cols(t), "import_id": again.id}))
        sess.commit()


# ---------- gate 1: "was" names the earlier subject when it changed ----------


def test_the_hand_count_of_the_ten_oclock_trades_holds():
    trips = json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text("utf-8"))
    at_ten = {
        t["trip_id"]
        for t in trips
        if datetime.fromisoformat(t["entry_ts"].replace("Z", "+00:00")).astimezone(IST).hour == 10
    }
    assert at_ten == TEN and len(TEN) == 21


def test_a_changed_subject_is_named_and_a_same_one_is_not():
    side = H.Side(label="x", net=D("-5"), trades=1, href=None, enough=True)
    now = [
        H.Remember("hour", "Your costliest hour", side, subject="09:00 in A"),
        H.Remember("run", "Your longest losing run", side, subject="01 Sep 2026"),
        H.Remember("first-30", "Your first 30 minutes", side),
    ]
    before = [
        H.Remember("hour", "Your costliest hour", replace(side, net=D("-9")), subject="10:00 in A"),
        H.Remember(
            "run", "Your longest losing run", replace(side, net=D("-7")), subject="01 Sep 2026"
        ),
        H.Remember("first-30", "Your first 30 minutes", replace(side, net=D("-3"))),
    ]
    got = H.with_was(now, before)
    assert [r.was for r in got] == [D("-9"), D("-7"), D("-3")]
    assert [r.was_subject for r in got] == ["10:00 in A", None, None]


def test_a_run_is_named_by_its_days():
    assert H._run_days(["2026-09-07"]) == "07 Sep 2026"
    assert H._run_days(["2026-09-07", "2026-09-08", "2026-09-09"]) == "07 Sep 2026 to 09 Sep 2026"


def test_one_reading_says_no_was(client):
    for hero in ("clock", "behaviour"):
        assert all("was" not in i.split() for i in remembered(client, hero)), hero


def test_the_costliest_hour_names_the_hour_it_was(client, engine):
    read_again(engine, "a", TEN)
    hour = item(remembered(client, "clock"), "Your costliest hour")
    assert re.search(r"−₹6,850\s+was 10:00 in WIDGETOIL options, −₹13,250", hour), hour


def test_the_same_hour_says_a_bare_was(client, engine):
    # Without t06 (Wednesday 10:00, -2,000): still 10:00, now -11,250.
    read_again(engine, "b", {"t06"})
    hour = item(remembered(client, "clock"), "Your costliest hour")
    assert re.search(r"−₹11,250\s+was\s+−₹13,250", hour), hour


def test_the_busiest_day_names_the_day_it_was(client, engine):
    read_again(engine, "c", {"t19", "t20", "t21", "t22", "t04"})
    busiest = item(remembered(client, "behaviour"), "Your busiest day")
    assert re.search(r"−₹1,000\s+was 07 Sep 2026, −₹12,000", busiest), busiest
    assert "09 Sep 2026, across 6 trades" in busiest, busiest


def test_the_same_busiest_day_says_a_bare_was(client, engine):
    # Without t26 (07 Sep, -1,000): 07 Sep still the busiest with 7, now -11,000.
    read_again(engine, "d", {"t26"})
    busiest = item(remembered(client, "behaviour"), "Your busiest day")
    assert re.search(r"−₹11,000\s+was\s+−₹12,000", busiest), busiest


def test_every_number_whose_subject_can_change_carries_one(client, engine):
    """The clock's hour, the behaviour screen's three: each has its subject, and it is the
    words the number already prints (no new words, no new figure)."""
    from services.production.api import scope_facts as SF
    from services.production.mirror import loader

    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).one()
        trader = sess.get(m.Trader, imp.trader_id)
        trips, imp = loader.load_for(sess, trader)
        rec = H.Record(trips, imp, SF.record_context(trips), loader.expiries_for(sess, imp))
    keys = {r.key: r for hero in ("clock", "behaviour") for r in H.BUILDERS[hero].remember(rec)}
    assert keys["costliest-hour"].subject == keys["costliest-hour"].figure.label
    assert keys["busiest-day"].subject == keys["busiest-day"].figure.label == "07 Sep 2026"
    assert keys["most-trades-days"].subject == keys["most-trades-days"].figure.label
    assert keys["longest-run"].subject


# ---------- gate 2: the bar blocks say why the rest weren't measured ----------


def _store(engine, reasons: dict[str, str]) -> None:
    """Every trade measured as the bar-figure job writes it, except those in `reasons`."""
    trips = json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text("utf-8"))
    losers = [t["trip_id"] for t in trips if float(t["net"]) < 0]
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import)).first()
        for i, t in enumerate(trips):
            tid = t["trip_id"]
            if tid in reasons:
                prior = NO_SERIES_PRIOR if reasons[tid] == NO_SERIES_JOB else "no single direction"
                row = {"reason": reasons[tid], "prior_minute": json.dumps({"d": 1, "x": prior})}
            else:
                row = {
                    "reason": None,
                    "way": "3",
                    "against": "1",
                    "took": "-10" if tid in losers else "5",
                    "path": json.dumps(["0"] * 30 + ["4" if i < 21 else "-2"]),
                    "after_exit": json.dumps(["0"] * 31),
                    "prior_minute": json.dumps(
                        {"d": 1, "x": None, "b": 1 if i < 26 else -1, "a": {"30": 1}}
                    ),
                }
            sess.add(
                m.BarTradeFigure(
                    import_id=imp.id, trip_id=tid, short=False, underlying="WIDGETOIL", **row
                )
            )
        sess.commit()


def bar_block(client, key: str) -> str:
    return text(section(client.get("/scope/hero/after-loss").text, f'data-hero-block="{key}"'))


@pytest.mark.parametrize(
    ("key", "line"),
    [
        ("before", "4 trades weren't measured: no minute prices."),
        ("after", "The other 4 had no minute prices."),
        ("after-close", "4 trades weren't measured: no minute prices."),
    ],
)
def test_the_rest_had_no_minute_prices(client, engine, key, line):
    _store(engine, {t: NO_SERIES_JOB for t in UNMEASURED})
    said = bar_block(client, key)
    assert line in said, said


def test_after_you_clicked_reads_on_from_its_meter(client, engine):
    _store(engine, {t: NO_SERIES_JOB for t in UNMEASURED})
    said = bar_block(client, "after")
    assert "36 of 40 trades measured. The other 4 had no minute prices." in said, said


@pytest.mark.parametrize("key", ["after", "after-close"])
def test_other_reasons_are_named_not_folded_into_no_prices(client, engine, key):
    _store(
        engine,
        {
            "t01": NO_SERIES_JOB,
            "t07": NO_SERIES_JOB,
            "t16": NO_DIRECTION_JOB,
            "t27": NO_DIRECTION_JOB,
        },
    )
    said = bar_block(client, key)
    assert "no minute prices" not in said, said
    assert said.count(NO_DIRECTION_JOB) == 1, said  # said once, not again by a second line
    assert f"weren't measured: {NO_SERIES_JOB} (2), {NO_DIRECTION_JOB} (2)." in said, said


@pytest.mark.parametrize("key", ["before", "after", "after-close"])
def test_when_every_trade_was_measured_nothing_is_added(client, engine, key):
    _store(engine, {})
    said = bar_block(client, key)
    assert "weren't measured" not in said and "The other" not in said, said
    assert "no minute prices" not in said, said
