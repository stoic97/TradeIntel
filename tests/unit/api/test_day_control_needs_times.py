"""Your process's Day control reads the order of trades within a day, so it needs trade times.

"On N days you were down more than that at some point" is the lowest running total of a day,
its trades taken in the order they closed. A Dhan Global Transactions file writes every row at
midnight, so on such a record that order is only the order of the rows, and the low is made up.

* The row is tagged as needing trade times (``scope_map.VIEW_FIELDS``).
* On a record with no times it keeps its place on the page and keeps his usual losing day,
  which is worked from each day's total and needs no times. Only the days down more than that at
  some point say "Not in your file: trade times", as "Your size after a loss" does: its label
  and the state, no count.
* On a record that mixes timed and timeless days it counts the timed days only, and says how
  many contract-days it leaves out, in the words the ID strip and the held page already use.
* On a record with times it is unchanged.

Every trade is made up; the expected figures are worked by hand in the comments.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest

from services.production.api import process as P
from services.production.api import scope_map as SM
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload_client

IST = ZoneInfo("Asia/Kolkata")
D = Decimal

TIMES_SAID = "Not in your file: trade times"  # the signed state (1464)
AT_SOME_POINT = "at some point"


def trip(tid: str, day: str, net, hhmm: str | None = "10:00") -> mx.Trip:
    """A made-up option trade. ``hhmm=None`` is a day-level line: opened and closed at midnight."""
    if hhmm is None:
        entry = leave = datetime.fromisoformat(f"{day}T00:00:00").replace(tzinfo=IST)
    else:
        entry = datetime.fromisoformat(f"{day}T{hhmm}:00").replace(tzinfo=IST)
        leave = entry + timedelta(minutes=20)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=day,
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=D(str(net)),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("NIFTY", "OPT", "Buy", 1, None, None, D(str(net))),),
    )


def _plain(markup) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(markup))).strip()


def _day_control(trips) -> P.Row:
    return next(r for r in P.build(P.Reading(trips)) if r.key == "day-control")


# Timed days, exits in order. A (2 Mar) -200, -300, +600: running -200, -500, +100, so it dipped
# to -500 and finished +100. B (3 Mar) -100, -400: dipped to -500, finished -500. C (4 Mar) -150,
# E (5 Mar) -50, F1-F7 (6 to 16 Mar) -150 each.
TIMED = [
    trip("a1", "2026-03-02", -200, "09:30"),
    trip("a2", "2026-03-02", -300, "10:30"),
    trip("a3", "2026-03-02", 600, "11:30"),
    trip("b1", "2026-03-03", -100, "09:30"),
    trip("b2", "2026-03-03", -400, "10:30"),
    trip("c1", "2026-03-04", -150),
    trip("e1", "2026-03-05", -50),
    *(
        trip(f"f{k}", f"2026-03-{dd}", -150)
        for k, dd in enumerate(("06", "09", "10", "11", "12", "13", "16"), start=1)
    ),
]

# Day-level lines with no times. Z (17 Mar): z1 -400, z2 +600, finished +200; read in the order
# of their ids it "dipped" to -400, an order the file never gave. Y (18 Mar): y1 -300, a losing
# day, which in id order would also be a day "down more than that and finished lower".
TIMELESS = [
    trip("z1", "2026-03-17", -400, None),
    trip("z2", "2026-03-17", 600, None),
    trip("y1", "2026-03-18", -300, None),
]

# The mixed record's losing days: B -500, Y -300, C and F1-F7 -150 (eight), E -50: eleven, the
# median (the 6th) -150, the same usual losing day as the timed days alone. Counted over the
# timed days only: down more than 150 at some point A and B, 2 days; finished lower B, 1 of them.
# Z and Y are left out of both counts: 3 contract-days with no times.
MIXED = TIMED + TIMELESS


# ---------- the tag ----------


def test_day_control_is_tagged_as_needing_trade_times():
    assert SM.fields_of("process:day-control") == {SM.TIMES}


# ---------- a record with times: unchanged ----------


def test_a_timed_record_reads_as_before_with_no_left_out_line():
    row = _day_control(TIMED)
    assert [ln.key for ln in row.lines] == ["day-control"]
    assert _plain(row.lines[0].text) == (
        "Your usual losing day: −₹150. On 2 days you were down more than that at some "
        "point; on 1 of them you finished lower than that."
    )


# ---------- a record that mixes timed and timeless days ----------


def test_a_mixed_record_counts_the_timed_days_only():
    row = _day_control(MIXED)
    main = next(ln for ln in row.lines if ln.key == "day-control")
    assert _plain(main.text) == (
        "Your usual losing day: −₹150. On 2 days you were down more than that at some "
        "point; on 1 of them you finished lower than that."
    )
    assert main.sets["dipped"] == frozenset({"a1", "a2", "a3", "b1", "b2"})
    assert main.sets["fell"] == frozenset({"b1", "b2"})


def test_a_mixed_record_says_how_many_contract_days_it_leaves_out():
    row = _day_control(MIXED)
    said = [_plain(ln.text) for ln in row.lines if ln.key != "day-control"]
    assert said == ["3 contract-days with no times are left out."]


def test_one_timeless_line_left_out_is_said_in_the_singular():
    row = _day_control(TIMED + [trip("y1", "2026-03-18", -300, None)])
    said = [_plain(ln.text) for ln in row.lines if ln.key != "day-control"]
    assert said == ["1 contract-day with no time is left out."]


# ---------- a record with no times: the page ----------


def _upload(client, files):
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", (name, body.encode(), "text/csv")) for name, body in files],
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:400]
    return client


def _text(html: str) -> str:
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


@pytest.fixture()
def timeless(engine):
    """A Global Transactions record alone: 40 contract-days on 20 days, 11 of them losing days
    (worked from LONG_GLOBAL_TEXT's rows), so on its old reading Day control printed a count."""
    return _upload(upload_client(engine), [("global.csv", TR.LONG_GLOBAL_TEXT)])


def _rows(html: str) -> list[tuple[str, str]]:
    return re.findall(r'<section class="process__row" id="([^"]+)">(.*?)</section>', html, re.S)


def test_on_a_record_with_no_times_day_control_keeps_its_place_and_its_usual_losing_day(
    timeless,
):
    html = timeless.get("/process").text
    rows = _rows(html)
    keys = [k for k, _ in rows]
    assert "day-control" in keys, keys
    assert keys.index("day-control") < keys.index("execution")  # in its place, not moved last
    body = dict(rows)["day-control"]
    said = _text(body)
    # LONG_GLOBAL_TEXT's day n nets 65 x (n + 1) - 65 x (5 + 3 x (n mod 5)) - 20. Its 11 losing
    # days, sorted: -800, -670, -540, -475, -410, -345, -280, -215, -150, -85, -20; the median,
    # the 6th of 11, is -345.
    assert re.search(r"Your usual losing day: −₹345 ?\.", said), said
    assert AT_SOME_POINT not in _text(html)
    assert "you finished lower than that" not in said


def test_on_a_record_with_no_times_the_days_down_line_says_the_field_in_place(timeless):
    body = dict(_rows(timeless.get("/process").text))["day-control"]
    line = re.search(
        r'<p class="body process__line">(?:(?!</p>).)*?data-missing.*?</p>', body, re.S
    )
    assert line is not None, body
    label = re.search(r'<span class="process__label">(.*?)</span>', line.group(0), re.S)
    assert label is not None
    assert _text(label.group(1)).strip() == P.LABELS["dipped"]  # its label, as plain words
    assert TIMES_SAID in _text(line.group(0))
    assert 'class="num' not in line.group(0)  # no count beside the state
    assert "line=dipped" not in body and "line=fell" not in body  # nothing opens a made-up set


def test_on_a_record_with_no_times_the_usual_losing_day_keeps_its_measure():
    # Built from the made-up day-level lines alone: the usual is kept with its measure, so the
    # earlier reading's figure still sits beside it.
    row = _day_control(
        [trip(f"x{k}", f"2026-03-{dd:02d}", -100 * k, None) for k, dd in enumerate(range(2, 14), 1)]
    )
    usual = next(ln for ln in row.lines if ln.measure is not None)
    assert _plain(usual.text) == "Your usual losing day: −₹650."
    assert AT_SOME_POINT not in " ".join(_plain(ln.text) for ln in row.lines)
