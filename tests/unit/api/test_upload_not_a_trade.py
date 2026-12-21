"""TICKET-1282, review of #419: the broker's own lines are counted and said, never dropped.

A line a reader takes for the broker's own (Fyers' offsetting NDIR entry, Upstox's note,
Angel One's per-order brokerage line) is a row: counted in the rows of the file, set aside
with the reason "Not a trade: the broker's own line.", and said on the import check. It asks
nothing of him, so a file whose only set-aside lines are these is still clean (1255). If a
reader's test were ever too wide, the trades it caught would be on the import check, not
gone. Then the one-file-per-period rule through the page: a day split across two files is
read whole from both, and a later file that only partly overlaps an earlier one keeps the
earlier file's other days. Every row is made up.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from scripts import make_fyers_fixture as fixture
from services.production.api.routes_identity import record_is_clean
from services.production.ctr.adapters import columns, table
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.upload import upload

# F1, a NIFTY weekly call on 11 Nov, and F2, a SENSEX weekly call on 12 Nov, with Fyers'
# offsetting entry beside F1: four trades and one line that is not a trade.
# Picked by name, not position: the fixture gained MCX rows (TICKET-1300).
NDIR = next(r for r in fixture.THIS_YEAR if r[9].startswith("NDIR"))
F1 = [
    r
    for r in fixture.THIS_YEAR
    if r[0] == "NIFTY26N1724000CE" and r[1].startswith("11 Nov") and r[3] == "Intraday"
]
F2 = [r for r in fixture.THIS_YEAR if r[0] == "SENSEX26N1982000CE"]
# A second pair on 11 Nov, at other times and another strike: the same day, other trades.
F5 = [
    ("NIFTY26N1724100CE", "11 Nov 2026, 01:30:00 PM", "SELL", "Intraday", "65", "90",
     "5,850.00", "Derivatives", "1.6E+15", "2.6E+13"),
    ("NIFTY26N1724100CE", "11 Nov 2026, 01:00:00 PM", "BUY", "Intraday", "65", "80",
     "5,200.00", "Derivatives", "1.6E+15", "2.6E+13"),
]  # fmt: skip
# F6 on 13 Nov: a SENSEX pair again, two lots smaller.
F6 = [
    ("SENSEX26N1982000CE", "13 Nov 2026, 11:30:00 AM", "SELL", "Intraday", "20", "240",
     "4,800.00", "Derivatives", "1.7E+15", "2.6E+13"),
    ("SENSEX26N1982000CE", "13 Nov 2026, 11:00:00 AM", "BUY", "Intraday", "20", "220",
     "4,400.00", "Derivatives", "1.7E+15", "2.6E+13"),
]  # fmt: skip

WITH_ITS_LINE = fixture.build([*F2, NDIR, *F1])


def latest(engine) -> m.Import:
    with make_session(engine) as sess:
        imp = sess.scalars(select(m.Import).order_by(m.Import.id.desc())).first()
        assert imp is not None
        return imp


def set_aside(engine, imp: m.Import) -> list[tuple[str, str | None]]:
    with make_session(engine) as sess:
        return [
            (r.raw_text, r.reason)
            for r in sess.scalars(
                select(m.ImportRow).where(
                    m.ImportRow.import_id == imp.id, m.ImportRow.status == "EXCLUDED"
                )
            )
        ]


def trips_of(engine, imp: m.Import) -> list[tuple]:
    with make_session(engine) as sess:
        return sorted(
            (t.symbol, t.entry_ts.isoformat(), t.quantity)
            for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id))
        )


def facts(html: str) -> dict[str, str]:
    """The import check's facts list, label to figure, tags taken out (a line under a figure,
    such as a kind of row set aside, follows it after a space)."""
    pairs = re.findall(r"<dt>(.*?)</dt><dd[^>]*>(.*?)</dd>", html, re.DOTALL)

    def plain(s: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()

    return {plain(k): plain(v) for k, v in pairs}


# ---------- change 2: counted, set aside with its reason, said ----------


def test_the_offsetting_entry_is_a_row_set_aside_with_its_reason(client, engine):
    response = upload(client, content=WITH_ITS_LINE, name="tradebook.csv")
    assert response.status_code == 303, response.text[:400]
    imp = latest(engine)
    assert (imp.rows_in, imp.rows_parsed, imp.rows_excluded) == (5, 4, 1)
    ((raw, reason),) = set_aside(engine, imp)
    assert "NDIR" in raw and reason == table.NOT_A_TRADE
    assert len(trips_of(engine, imp)) == 2


def test_a_file_whose_only_set_aside_line_is_the_brokers_own_is_clean(client, engine):
    """1255's clean record is untouched: the line asks nothing of him, so he goes home."""
    assert upload(client, content=WITH_ITS_LINE).headers["location"] == "/"
    imp = latest(engine)
    with make_session(engine) as sess:
        assert record_is_clean(sess, sess.get(m.Import, imp.id))


def test_the_import_check_counts_it_and_says_it_is_not_a_trade(client, engine):
    upload(client, content=WITH_ITS_LINE)
    said = facts(client.get(f"/imports/{latest(engine).id}").text)
    assert said["Rows in the file"] == "5 rows"
    assert said["Rows we could read"] == "4 rows"
    # 1327: the kind is said under the count, in the ruling's words on that ticket.
    assert said["Rows set aside"] == "1 row 1 is the broker's own line"


def test_a_file_with_no_such_line_says_nothing_of_it(client, engine):
    upload(client, content=fixture.build([*F2, *F1]))
    said = facts(client.get(f"/imports/{latest(engine).id}").text)
    assert said["Rows set aside"] == "0 rows"
    assert "broker's own" not in client.get(f"/imports/{latest(engine).id}").text


def test_a_test_too_wide_shows_the_trades_it_caught_rather_than_losing_them(
    client, engine, monkeypatch
):
    """Were Fyers' test to take every sell for its own line, the sells would be counted and
    set aside on the import check, each with the reason: never silently gone."""
    monkeypatch.setattr(
        columns, "not_a_trade", lambda _map, row: row.get("Side", "").strip() == "SELL"
    )
    upload(client, content=WITH_ITS_LINE)
    imp = latest(engine)
    assert (imp.rows_in, imp.rows_parsed, imp.rows_excluded) == (5, 2, 3)
    assert all(reason == table.NOT_A_TRADE for _, reason in set_aside(engine, imp))
    said = facts(client.get(f"/imports/{imp.id}").text)
    assert said["Rows set aside"] == "3 rows 3 are the broker's own lines"


# ---------- Vishal's note 4, and 1272's note 1, through the page ----------


def test_a_day_split_across_two_files_is_read_whole_from_both(client, engine):
    """Two files that each hold other trades of 11 Nov (not a newer download of the other):
    every trade of the day is in the record, none twice."""
    upload(client, content=fixture.build([*F2, *F1]), name="tradebook-a.csv")
    upload(client, content=fixture.build(F5), name="tradebook-b.csv")
    trips = trips_of(engine, latest(engine))
    assert len(trips) == 3 and len(set(trips)) == 3
    assert {quantity for symbol, _, quantity in trips if symbol == "NIFTY"} == {130, 65}


def test_a_later_file_that_partly_overlaps_keeps_the_earlier_files_other_days(client, engine):
    """The earlier file holds 11 and 12 Nov; the later one 12 and 13 Nov. 11 Nov stays in the
    record, 12 Nov is counted once, 13 Nov joins."""
    upload(client, content=fixture.build([*F2, *F1]), name="tradebook-a.csv")
    upload(client, content=fixture.build([*F6, *F2]), name="tradebook-b.csv")
    trips = trips_of(engine, latest(engine))
    assert len(trips) == 3 and len(set(trips)) == 3
    days = sorted(entry[:10] for _, entry, _ in trips)
    assert days == ["2026-11-11", "2026-11-12", "2026-11-13"]
