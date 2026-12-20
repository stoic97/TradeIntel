"""TICKET-1312: MAE and MFE, named and summed up.

The bar-figures worker already stores, per trade, how far the underlying went his way (MFE) and
against him (MAE) while he held, in the underlying's points (the 20 Nov ruling keeps them in
points). This ticket names them on the day chart, adds the median MAE and MFE of his winners
beside his losers' to the Execution row, and says how many trades have figures at all.

The words are typed from the D9 request on the ticket (comment 18638, signed in 18639). Every
trade and figure here is made up and worked by hand in the comments.
"""

from __future__ import annotations

import html
import importlib
import re
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
REPO = Path(__file__).resolve().parents[3]

LINE = (
    "In NIFTY, while open, your winners went a median 5 points against you (MAE) and 60 points "
    "your way (MFE); your losers went 40 points against you and 15 points your way, in the "
    "underlying's points, not your option's price."
)


def P():
    return importlib.import_module("services.production.api.process")


def trip(tid: str, net, minutes: int, i: int = 0) -> mx.Trip:
    entry = datetime(2026, 3, 2, 9, 30, tzinfo=IST) + timedelta(days=i // 5)
    leave = entry + timedelta(minutes=minutes)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=minutes * 60,
        net=D(str(net)),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("NIFTY", "OPT", "Buy", 1, None, None, D(str(net))),),
    )


def bars(way=None, against=None, took=1, reason=None, underlying="NIFTY"):
    return P().Bars(
        underlying=underlying,
        way=None if way is None else D(str(way)),
        took=None if took is None else D(str(took)),
        reason=reason,
        against=None if against is None else D(str(against)),
    )


def record(n_won: int = 30, n_lost: int = 30):
    """30 winners (net +50) that went 5 against and 60 his way; 30 losers (net -50) that went 40
    against and 15 his way. Each held 60 minutes. Medians: winners 5 and 60, losers 40 and 15."""
    winners = [trip(f"w{i}", 50, 60, i) for i in range(n_won)]
    losers = [trip(f"l{i}", -50, 60, i) for i in range(n_lost)]
    figures = {t.trip_id: bars(60, 5) for t in winners}
    figures.update({t.trip_id: bars(15, 40) for t in losers})
    return winners, losers, figures


def execution(trips, figures):
    p = P()
    rows = p.build(p.Reading(trips, figures=figures), None)
    return next(r for r in rows if r.key == "execution")


def words(line) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(line.text)))).strip()


def excursion(row):
    return next(ln for ln in row.lines if ln.key.startswith("excursion-"))


# ---------- gate 3: winners beside losers ----------


def test_the_median_mae_and_mfe_of_winners_sit_beside_losers():
    winners, losers, figures = record()
    assert words(excursion(execution(winners + losers, figures))) == LINE


def test_each_side_opens_exactly_its_trades():
    p = P()
    winners, losers, figures = record()
    trips = winners + losers
    line = excursion(execution(trips, figures))
    won = frozenset(t.trip_id for t in winners)
    lost = frozenset(t.trip_id for t in losers)
    assert set(line.sets.values()) == {won, lost}
    for key, ids in line.sets.items():
        assert p.members(trips, key, figures=figures) == ids


def test_a_side_with_no_trades_is_left_out():
    winners, _losers, figures = record()
    more = [trip(f"x{i}", 50, 60, i) for i in range(10)]
    figures.update({t.trip_id: bars(60, 5) for t in more})
    text = words(excursion(execution(winners + more, figures)))
    assert "your winners went a median 5 points against you (MAE) and 60 points your way" in text
    assert "losers" not in text


def test_under_30_held_trades_draws_no_excursion_line():
    winners, losers, figures = record(5, 5)
    row = execution(winners + losers, figures)
    assert not any(ln.key.startswith("excursion-") for ln in row.lines)


# ---------- gate 3: the minimum is each side's own (founder's ruling, 19 Dec) ----------


def test_1_winner_and_29_losers_shows_no_median_for_either():
    winners, losers, figures = record(1, 29)
    line = excursion(execution(winners + losers, figures))
    assert words(line) == (
        "In NIFTY, while open, your winners: 1 trade, too few; your losers: 29 trades, too few."
    )
    assert "median" not in words(line) and not line.meets


def test_30_winners_and_30_losers_shows_both_medians():
    winners, losers, figures = record(30, 30)
    line = excursion(execution(winners + losers, figures))
    assert words(line) == LINE and line.meets


def test_29_winners_and_30_losers_shows_only_the_losers_median():
    winners, losers, figures = record(29, 30)
    assert words(excursion(execution(winners + losers, figures))) == (
        "In NIFTY, while open, your losers went a median 40 points against you (MAE) and 15 "
        "points your way (MFE), in the underlying's points, not your option's price. "
        "Your winners: 29 trades, too few."
    )


def test_30_winners_and_29_losers_shows_only_the_winners_median():
    winners, losers, figures = record(30, 29)
    assert words(excursion(execution(winners + losers, figures))) == (
        "In NIFTY, while open, your winners went a median 5 points against you (MAE) and 60 "
        "points your way (MFE), in the underlying's points, not your option's price. "
        "Your losers: 29 trades, too few."
    )


def test_a_too_few_count_opens_exactly_its_sides_trades():
    p = P()
    winners, losers, figures = record(1, 29)
    trips = winners + losers
    line = excursion(execution(trips, figures))
    assert set(line.sets.values()) == {
        frozenset(t.trip_id for t in winners),
        frozenset(t.trip_id for t in losers),
    }
    for key, ids in line.sets.items():
        assert p.members(trips, key, figures=figures) == ids


def test_short_holds_and_unmeasured_trades_are_left_out_of_the_medians():
    # Short holds and trades with no MAE are not in the medians: adding them changes nothing.
    winners, losers, figures = record()
    short = [trip(f"s{i}", 50, 20, i) for i in range(5)]
    figures.update({t.trip_id: bars(900, 900) for t in short})
    no_mae = [trip(f"n{i}", 50, 60, i) for i in range(5)]
    figures.update({t.trip_id: bars(900, None) for t in no_mae})
    assert words(excursion(execution(winners + losers + short + no_mae, figures))) == LINE


def test_the_median_of_an_even_count_is_the_middle_of_the_two():
    # Winners' MAE 2, 4, ..., 60 (30 trades): the 15th and 16th are 30 and 32, median 31.
    winners = [trip(f"w{i}", 50, 60, i) for i in range(30)]
    losers = [trip(f"l{i}", -50, 60, i) for i in range(30)]
    figures = {t.trip_id: bars(60, 2 * (i + 1)) for i, t in enumerate(winners)}
    figures.update({t.trip_id: bars(15, 40) for t in losers})
    assert "your winners went a median 31 points against you" in words(
        excursion(execution(winners + losers, figures))
    )


# ---------- coverage: how many trades have figures ----------


def test_the_row_says_how_many_trades_have_figures():
    winners, losers, figures = record()
    extra = [trip(f"e{i}", 50, 60, i) for i in range(3)]
    figures.update({t.trip_id: bars(reason="no market data for this underlying") for t in extra})
    row = execution(winners + losers + extra, figures)
    note = (
        "60 of 63 trades have market figures from minute bars; each of the others shows why on "
        "its day's chart."
    )
    assert note in row.notes


def test_one_trade_with_no_figures_has_its_own_note():
    # D9 (rikk, 19 Dec): one trade says "has" and "it", not "have" and "each of the others".
    lone = [trip("o1", 50, 60)]
    figures = {"o1": bars(reason="no market data for this underlying")}
    row = execution(lone, figures)
    note = "0 of 1 trade has market figures from minute bars; it shows why on its day's chart."
    assert note in row.notes


def test_the_coverage_words_for_one_trade_and_for_many():
    p = P()
    assert p.coverage_words(0, 1) == (
        "0 of 1 trade has market figures from minute bars; it shows why on its day's chart."
    )
    assert p.coverage_words(1, 1) == "1 of 1 trade has market figures from minute bars."
    assert p.coverage_words(3, 5) == (
        "3 of 5 trades have market figures from minute bars; each of the others shows why on "
        "its day's chart."
    )


def test_no_coverage_note_when_every_trade_has_figures():
    winners, losers, figures = record()
    row = execution(winners + losers, figures)
    assert not any("have market figures from minute bars" in n for n in row.notes)


# ---------- the stored figures: MAE is read back ----------


def test_bars_carry_mae_and_default_it_to_none():
    p = P()
    assert p.Bars(underlying="NIFTY", way=D(1), took=D(1), reason=None).against is None


def test_the_stored_mae_is_read_back():
    import os
    from datetime import UTC

    from services.production.api import process_bars
    from services.production.db import models as m
    from services.production.db.session import make_engine, make_session, run_migrations

    engine = make_engine(os.environ["SCOPE_DB"])
    run_migrations(engine)
    with make_session(engine) as sess:
        now = datetime.now(UTC)
        trader = m.Trader(
            display_name="t", login_id="mae-reader", password_hash="x", created_at=now
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="f" * 64,
            original_name="t.csv",
            size=1,
            stored_path="x",
            uploaded_at=now,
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
            code_version="t",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=1,
            rows_parsed=1,
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=1,
            density_default_unit="day",
            created_at=now,
        )
        sess.add(imp)
        sess.flush()
        sess.add(
            m.BarTradeFigure(
                import_id=imp.id,
                trip_id="a1",
                underlying="NIFTY",
                reason=None,
                way="60",
                against="5",
                took="1",
                path=None,
                short=False,
            )
        )
        sess.flush()
        got = process_bars.stored(sess, imp.id)
    assert got["a1"].against == D(5)


# ---------- the day chart names them ----------


def test_the_day_chart_writes_the_gates_sentence_on_both_lists():
    src = (REPO / "services/production/api/templates/scope/_market_chart.html").read_text(
        encoding="utf-8"
    )
    assert src.count("pts against you (MAE) and") == 2
    assert src.count("pts your way (MFE) while open · You took") == 2


# ---------- gate 1: the definitions ----------


def test_definitions_name_mae_and_mfe_in_points():
    text = (REPO / "docs/product/definitions_v1.md").read_text(encoding="utf-8")
    assert "Maximum adverse excursion (MAE)" in text
    assert "Maximum favourable excursion (MFE)" in text
    start = text.index("Maximum adverse excursion (MAE)")
    section = text[start:]
    assert "underlying's points" in section and "bar_figures" in section
    assert "**(closed here)** Pending the research seat's sign-off" in section


# ---------- the words ----------


def test_no_forbidden_words_or_claims():
    lowered = LINE.lower()
    for word in NEVER_USED:
        assert word.lower() not in lowered, word
    for pattern, why in CLAIM_PATTERNS:
        assert not re.search(pattern, LINE, re.I), why
