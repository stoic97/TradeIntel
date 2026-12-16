"""TICKET-1181: mcx_sessions.yaml carries MCX's 2021-2023 sessions, each from its own circular.

The 32 lines are every MCX crude session that was not a full weekday from 15 Mar 2021 to 1 May 2023,
read from MCX's holiday circulars (931/2020, 764/2021, 710/2022) and its two muhurat circulars
(671/2021, 586/2022). They serve the in-sample session check only: the challenge calendar and the
day store's session check keep their own start, 25 Dec 2025, so a day with no line before it is
never taken for a normal session. Every bar here is made up.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from services.shared.market import closures
from services.shared.market import day_store as ds
from services.shared.market import series as ms

D = date.fromisoformat
H931, H764, H710 = (
    ("MCX/TRD/931/2020", "11 Dec 2020"),
    ("MCX/TRD/764/2021", "10 Dec 2021"),
    ("MCX/TRD/710/2022", "9 Dec 2022"),
)

# (day, kind, the circular its line cites, its holiday)
LINES = [
    ("2021-04-02", "closed", H931, "Good Friday"),
    ("2022-01-26", "closed", H764, "Republic Day"),
    ("2022-04-15", "closed", H764, "Good Friday"),
    ("2022-08-15", "closed", H764, "Independence Day"),
    ("2023-01-26", "closed", H710, "Republic Day"),
    ("2023-04-07", "closed", H710, "Good Friday"),
    ("2021-03-29", "evening_only", H931, "Holi"),
    ("2021-04-14", "evening_only", H931, "Ambedkar Jayanti"),
    ("2021-04-21", "evening_only", H931, "Ram Navami"),
    ("2021-05-13", "evening_only", H931, "Id-Ul-Fitr"),
    ("2021-07-21", "evening_only", H931, "Bakri Id"),
    ("2021-08-19", "evening_only", H931, "Moharram"),
    ("2021-09-10", "evening_only", H931, "Ganesh Chaturthi"),
    ("2021-10-15", "evening_only", H931, "Dussehra"),
    ("2021-11-04", "evening_only", H931, "Laxmi Pujan"),
    ("2021-11-05", "evening_only", H931, "Balipratipada"),
    ("2021-11-19", "evening_only", H931, "Guru Nanak Jayanti"),
    ("2022-03-01", "evening_only", H764, "Mahashivratri"),
    ("2022-03-18", "evening_only", H764, "Holi"),
    ("2022-04-14", "evening_only", H764, "Mahavir Jayanti"),
    ("2022-05-03", "evening_only", H764, "Id-Ul-Fitr"),
    ("2022-08-09", "evening_only", H764, "Moharram"),
    ("2022-08-31", "evening_only", H764, "Ganesh Chaturthi"),
    ("2022-10-05", "evening_only", H764, "Dussehra"),
    ("2022-10-24", "evening_only", H764, "Laxmi Pujan"),
    ("2022-10-26", "evening_only", H764, "Balipratipada"),
    ("2022-11-08", "evening_only", H764, "Guru Nanak Jayanti"),
    ("2023-03-07", "evening_only", H710, "Holi"),
    ("2023-03-30", "evening_only", H710, "Ram Navami"),
    ("2023-04-04", "evening_only", H710, "Mahavir Jayanti"),
    ("2023-04-14", "evening_only", H710, "Ambedkar Jayanti"),
    ("2023-05-01", "evening_only", H710, "Maharashtra Day"),
]
MUHURAT = {
    "2021-11-04": ("MCX/TRD/671/2021", "21 Oct 2021"),
    "2022-10-24": ("MCX/TRD/586/2022", "11 Oct 2022"),
}
IN_SAMPLE = (date(2021, 3, 15), date(2023, 5, 1))
CALENDAR_START = date(2025, 12, 25)


def bars(day: date, first: time, count: int) -> list[datetime]:
    t0 = datetime.combine(day, first)
    return [t0 + timedelta(minutes=i) for i in range(count)]


def full(day: date) -> list[datetime]:
    return bars(day, time(9, 0), 14 * 60 + 30)


def evening(day: date) -> list[datetime]:
    return [m for m in full(day) if m.hour >= 17]


# ---------- the 32 lines ----------


def test_there_are_32_lines_and_the_table_here_has_each_once():
    assert len(LINES) == 32 and len({d for d, *_ in LINES}) == 32


def test_every_line_is_present_with_its_kind():
    cal = ms.load_calendar()
    for day, kind, _src, name in LINES:
        got = cal.get(D(day))
        assert got is not None, f"{day} ({name}) has no line in mcx_sessions.yaml"
        assert got.kind == kind, f"{day} ({name}): {got.kind}, not {kind}"


def test_every_line_names_its_circular_by_number_and_date():
    cal = ms.load_calendar()
    for day, _kind, (number, dated), name in LINES:
        got = cal.get(D(day))
        assert got is not None, f"{day} ({name}) has no line in mcx_sessions.yaml"
        assert number in got.reason and dated in got.reason, f"{day}: {got.reason!r}"


def test_the_muhurat_lines_give_the_window_and_the_muhurat_circular():
    cal = ms.load_calendar()
    for day, (number, dated) in MUHURAT.items():
        got = cal.get(D(day))
        assert got is not None, f"{day} has no line in mcx_sessions.yaml"
        assert got.kind == "evening_only"
        assert "muhurat" in got.reason.lower() and "18:15–19:15" in got.reason, got.reason
        assert number in got.reason and dated in got.reason, got.reason


def test_the_lines_before_the_range_are_left_out_and_nothing_else_is_in_it():
    inside = {d for d in ms.load_calendar() if IN_SAMPLE[0] <= d <= IN_SAMPLE[1]}
    assert inside == {D(d) for d, *_ in LINES}
    assert not [d for d in ms.load_calendar() if d < IN_SAMPLE[0]], (
        "931's three rows before 15 Mar 2021 are outside the gate"
    )
    assert not [d for d in ms.load_calendar() if IN_SAMPLE[1] < d < CALENDAR_START]


def test_the_header_names_the_five_circulars_and_says_who_reads_the_2021_2023_lines():
    head = Path(ms.CALENDAR).read_text(encoding="utf-8").split("sessions:")[0]
    for number in (
        "MCX/TRD/931/2020",
        "MCX/TRD/764/2021",
        "MCX/TRD/710/2022",
        "MCX/TRD/671/2021",
        "MCX/TRD/586/2022",
        "mcxindia.com",
    ):
        assert number in head, number
    assert "in-sample" in head


def test_the_check_accepts_each_line_in_the_shape_it_says_and_refuses_a_full_session_there():
    cal = ms.load_calendar()
    for day, kind, _src, name in LINES:
        assert D(day) in cal, f"{day} ({name}) has no line in mcx_sessions.yaml"
        # a muhurat day is seen in its window (18:15-19:15), every other evening-only day from 17:00
        seen = (
            []
            if kind == "closed"
            else bars(D(day), time(18, 15), 60)
            if day in MUHURAT
            else evening(D(day))
        )
        assert ms.check_sessions(seen, D(day), D(day), cal).ok, (
            f"{day} ({name}) refused in the shape its line says"
        )
        refused = ms.check_sessions(full(D(day)), D(day), D(day), cal)
        assert not refused.ok, (
            f"{day} ({name}): a full session passed against a line that says {kind}"
        )


# ---------- the muhurat window ----------


def test_the_muhurat_window_is_the_circulars_trading_hour():
    cal = ms.load_calendar()
    outside = getattr(ms, "bars_outside_window", None)
    assert outside is not None, (
        "series.bars_outside_window does not exist: nothing checks a muhurat window"
    )
    for day in MUHURAT:
        entry = cal.get(D(day))
        assert entry is not None, f"{day} has no line in mcx_sessions.yaml"
        assert entry.window == (time(18, 15), time(19, 15)), entry
        hour = bars(
            D(day), time(18, 15), 60
        )  # 18:15 to 19:14, each stamped at the start of its minute
        assert hour[-1].time() == time(19, 14)
        assert outside(hour, entry) == []
        assert ms.check_sessions(hour, D(day), D(day), cal).ok
        for stray in (time(17, 30), time(19, 30), time(19, 15), time(18, 14)):
            odd = datetime.combine(D(day), stray)
            assert outside(hour + [odd], entry) == [odd], (
                f"{stray} is not inside the circular's 18:15–19:15"
            )


def test_check_sessions_refuses_a_bar_outside_the_stated_window_and_names_the_window():
    cal = ms.load_calendar()
    for day in MUHURAT:
        d = D(day)
        hour = bars(d, time(18, 15), 60)  # 18:15 to 19:14
        assert ms.check_sessions(hour, d, d, cal).ok
        for stray in (time(17, 30), time(19, 15), time(19, 30), time(18, 14)):
            got = ms.check_sessions(hour + [datetime.combine(d, stray)], d, d, cal)
            assert not got.ok, f"{day}: a bar at {stray} passed against a window of 18:15-19:15"
            assert [u[0] for u in got.unexplained] == [d]
            assert "18:15" in got.unexplained[0][1] and "19:15" in got.unexplained[0][1], (
                got.unexplained
            )


def test_a_day_without_a_window_is_checked_as_before():
    cal = ms.load_calendar()
    d = D("2026-01-15")
    assert cal[d].kind == "evening_only" and cal[d].window is None
    # an evening-only day with no window: bars from 17:00 and bars after 19:15 both still pass
    assert ms.check_sessions(evening(d), d, d, cal).ok
    assert ms.check_sessions(evening(d) + [datetime.combine(d, time(23, 0))], d, d, cal).ok
    assert not ms.check_sessions(full(d), d, d, cal).ok


def test_a_line_with_no_window_has_nothing_outside_it():
    outside = getattr(ms, "bars_outside_window", None)
    assert outside is not None, "series.bars_outside_window does not exist"
    entry = ms.load_calendar()[CALENDAR_START]
    assert entry.window is None
    assert outside(evening(CALENDAR_START), entry) == []


# ---------- the calendar keeps its own start ----------


def _with_a_2021_line(tmp_path) -> Path:
    """The shipped file with one 2021 line more, one the gate leaves out (26 Jan 2021)."""
    out = tmp_path / "mcx_sessions.yaml"
    text = Path(ms.CALENDAR).read_text(encoding="utf-8")
    out.write_text(
        text.rstrip("\n") + "\n  - {day: 2021-01-26, kind: closed, reason: a made-up 2021 line}\n",
        encoding="utf-8",
    )
    return out


def test_the_calendar_starts_on_25_dec_2025_with_2021_lines_in_the_file(tmp_path):
    file = _with_a_2021_line(tmp_path)
    assert D("2021-01-26") in ms.load_calendar(file)
    mcx = closures.calendars.__wrapped__(closures.CLOSURES, file)["MCX"]
    assert mcx.first == CALENDAR_START
    assert mcx.is_open(D("2021-01-26")) is None  # a day it cannot speak for is never assumed open
    assert D("2021-01-26") not in mcx.shut


def test_the_shipped_challenge_calendar_starts_on_25_dec_2025_and_never_calls_an_older_day_open():
    mcx = closures.calendars()["MCX"]
    assert mcx.first == CALENDAR_START
    for day in ("2022-01-26", "2021-11-04", "2023-05-01", "2023-05-02", "2024-03-25", "2025-12-24"):
        assert mcx.is_open(D(day)) is None, day
    assert mcx.is_open(CALENDAR_START) is False  # Christmas, the first line it speaks for


def test_the_day_store_check_starts_on_25_dec_2025_with_2021_lines_present():
    cal = ms.load_calendar()
    cal[D("2021-04-02")] = ms.SessionException(D("2021-04-02"), "closed", "a made-up 2021 line")
    check = ds.mcx_check(cal, time(9, 0))
    got = None
    try:
        got = check(D("2024-03-25"), evening(D("2024-03-25")))
    except ds.Refused as exc:
        pytest.fail(f"a 2024 day was checked against 2021-2023 lines: {exc}")
    assert got == ds.STAMPS_ONLY
    with pytest.raises(
        ds.Refused
    ):  # the first day it checks: Christmas 2025, closed, and these are bars
        check(CALENDAR_START, evening(CALENDAR_START))


def test_the_day_store_check_does_not_refuse_the_stretch_from_2_may_2023_to_24_dec_2025():
    check = ds.mcx_check(ms.load_calendar(), time(9, 0))
    day, refused, seen = D("2023-05-02"), [], 0
    while day < CALENDAR_START:
        for minutes in (
            evening(day),
            bars(day, time(9, 0), 5),
        ):  # holidays with evening bars; days not at the open
            seen += 1
            try:
                got = check(day, minutes)
            except ds.Refused as exc:
                refused.append(str(exc))
                continue
            assert got == ds.STAMPS_ONLY
        day += timedelta(days=1)
    assert seen > 1000 and not refused, refused[:3]


# ---------- the day-19 expiry does not read the old lines ----------


def test_the_day_19_expiry_for_a_month_in_2021_2023_is_what_it_is_without_the_old_lines(
    monkeypatch,
):
    """TICKET-1181: ``mcx_closed()`` feeds the crude futures expiry (the 19th, or the working day
    before it). The 2021-2023 lines belong to the in-sample session check, so they must not move an
    expiry: every month from 2021 to 2023 resolves as it does with no closed days, which is what
    main gave for those months before the lines existed."""
    from services.production.market import bar_figures as bf

    cal = ms.load_calendar()
    # Every real closed line in 2021-2023, and a made-up one on a 19th that would move its expiry.
    cal[D("2022-05-19")] = ms.SessionException(
        D("2022-05-19"), "closed", "made up, to see whether it is read"
    )
    monkeypatch.setattr(bf.ms, "load_calendar", lambda: cal)
    closed = bf.mcx_closed()
    assert not [d for d in closed if d < CALENDAR_START]
    for year in (2021, 2022, 2023):
        for month in range(1, 13):
            assert bf.crude_future_expiry(year, month, closed) == bf.crude_future_expiry(
                year, month, frozenset()
            ), (year, month)
    assert bf.crude_future_expiry(2022, 5, closed) == D(
        "2022-05-19"
    )  # a Thursday the made-up line calls closed
    assert bf.near_month(D("2022-05-19"), closed) == (2022, 5)
    assert (
        D("2026-01-26") in closed and CALENDAR_START in closed
    )  # from the start on, the lines still count
