"""TICKET-1090: a short record is never told "five worst days"; every page counts them one way.

The report's wording for the worst days counted is worst_count: "five" at five, the counted
figure below five. Under five the Home and Journal flag and the upload re-read row say
"trading days" (D9, 25 Nov, gate 3). The reveal keeps the words D9 signed (TICKET-1081). Records worked by hand, one trip a day, all losing:
  ONE    1 day:  -600.
  TWO    2 days: -600, -200.
  FOUR   4 days: -400, -300, -200, -100.
  FIVE   5 days: -500, -400, -300, -200, -100.
  SEVEN  7 days: the five above plus +900 and +700; the worst five are the losing ones.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from services.production.api import days_worth_a_look as worth
from services.production.api import routes_upload as up
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.reveal_page import reveal
from tests.helpers.scope_chapters import readable


def t(day, net):
    entry = datetime.fromisoformat(f"{day}T10:00:00+05:30")
    return mx.Trip(
        f"{day}-x",
        "CRUDEOIL",
        day,
        entry,
        entry + timedelta(minutes=10),
        600,
        Decimal(net),
        1,
        s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(),
    )


ONE = [t("2026-01-05", -600)]
TWO = [t("2026-01-05", -600), t("2026-01-06", -200)]
FOUR = [t(f"2026-01-0{i + 5}", -100 * (4 - i)) for i in range(4)]
FIVE = [t(f"2026-01-0{i + 5}", -100 * (5 - i)) for i in range(5)]
SEVEN = FIVE + [t("2026-02-02", 900), t("2026-02-03", 700)]

SHORT = [(ONE, "1"), (TWO, "2"), (FOUR, "4")]


def flag_labels(trips):
    return [
        f.label for flags in worth.flags_by_day(trips).values() for f in flags if "worst" in f.label
    ]


def every_flag(trips):
    return [
        f.label
        for flags in worth.flags_by_day(trips).values()
        for f in flags
        if "fact/worst-days" in f.href
    ]


def row_labels(trips):
    return [up._headline_figures(trips)[up.WORST_DAYS_ROW][0]]


@pytest.mark.parametrize("trips,n", SHORT, ids=["one", "two", "four"])
def test_a_short_record_flag_never_says_five(trips, n):
    labels = every_flag(trips)
    assert labels, "a losing day in a short record is still one of its worst days"
    for label in labels:
        assert "five" not in label.lower()
        assert "worst" not in label
        assert ("your only trading day" if n == "1" else f"your {n} trading days") in label


def test_flag_wording_for_one_and_two_days():
    assert every_flag(ONE) == ["This was your only trading day, and a losing one"]
    assert set(every_flag(TWO)) == {"This was one of your 2 trading days, and a losing one"}


@pytest.mark.parametrize("trips", [FIVE, SEVEN], ids=["exactly five", "more than five"])
def test_five_or_more_flag_says_five(trips):
    labels = flag_labels(trips)
    assert len(labels) == 5
    assert set(labels) == {"This was one of your five worst days"}


@pytest.mark.parametrize("trips,n", SHORT, ids=["one", "two", "four"])
def test_a_short_record_row_is_labelled_with_the_real_count(trips, n):
    (label,) = row_labels(trips)
    assert "five" not in label.lower()
    assert label == ("Your only trading day" if n == "1" else f"Your {n} trading days")


@pytest.mark.parametrize("trips", [FIVE, SEVEN], ids=["exactly five", "more than five"])
def test_five_or_more_row_says_five(trips):
    assert row_labels(trips) == ["Your five worst days"]


def test_the_reveal_keeps_the_words_d9_signed_for_a_short_record():
    """Signed in the D9 ruling (TICKET-1081): the reveal is not worded by worst_count."""
    two = readable(reveal(TWO))
    assert "five" not in two.lower()
    assert "Your two trading days" in two
    assert "Those two days came to" in two
    one = readable(reveal(ONE))
    assert "five" not in one.lower()
    assert "Your only trading day" in one
    assert "That day came to" in one


@pytest.mark.parametrize("trips", [FIVE, SEVEN], ids=["exactly five", "more than five"])
def test_the_reveal_at_five_or_more_reads_as_before(trips):
    text = readable(reveal(trips))
    assert "Your five worst days" in text


def test_the_flag_and_the_upload_row_say_the_same_words_for_two_days():
    (row,) = row_labels(TWO)
    assert all(row.lower() in label.lower() for label in every_flag(TWO))


def test_no_counted_days_never_reaches_the_reveal(client, monkeypatch):
    from services.production.api import routes_mirror

    monkeypatch.setattr(routes_mirror.loader, "load_for", lambda *a, **k: ([], None))
    r = client.get("/mirror/reveal", follow_redirects=True)
    text = r.text.lower()
    assert "zero" not in text
    assert "worst days" not in text and "worst day" not in text


def moved_rows(before_trips, now_trips):
    """What a re-read lists as moved, through the route's own _what_moved."""
    before, now = object(), object()
    by_import = {before: before_trips, now: now_trips}
    from services.production.api import routes_upload

    original = routes_upload.loader.load_for
    routes_upload.loader.load_for = lambda sess, trader, imp: (by_import[imp], None)
    try:
        return up._what_moved(None, None, before, now)
    finally:
        routes_upload.loader.load_for = original


def test_the_worst_days_row_keeps_its_place_when_the_count_changes():
    """4 counted days, then 5: the worst days' sum moved from -1000 to -1500. One row, not a
    row removed and another added."""
    rows = [r for r in moved_rows(FOUR, FIVE) if "days" in r["label"]]
    assert len(rows) == 1, [r["label"] for r in rows]
    (row,) = rows
    assert row["label"] == "Your five worst days"
    assert row["was"] == Decimal(-1000) and row["now"] == Decimal(-1500)


def test_a_row_that_did_not_move_is_not_listed_whatever_the_count():
    assert [r for r in moved_rows(FIVE, SEVEN) if "worst" in r["label"]] == []
