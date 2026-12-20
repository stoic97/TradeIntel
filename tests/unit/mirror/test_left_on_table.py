"""TICKET-1297: Post-exit excursion (first named Left on table).

For one closed trade with its instrument's own 1-minute bars: how far the price went his way after
he exited, to that session's close, in rupees before charges, floored at 0 (the definition rikk
signed in comment 18543 on the ticket). The bar-figure job works it out and stores it; the page
reads what it stored. The words are pinned to the D9 request (comment 18573), signed in 18574;
its one amended line is comment 18581, signed in 18582.

Every bar here is made up, and every expected rupee is worked by hand from the bars written below.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect

from services.production.api import after_closed as ACL
from services.production.market import bar_figures as BF
from services.production.market import left_on_table as LOT
from services.production.prices import layer as L
from services.shared.market import day_store as ds
from services.shared.market import series as ms

IST = timezone(timedelta(hours=5, minutes=30))
HEADER = b"timestamp,open,high,low,close,volume\n"
MON = date(2026, 3, 2)
P = 1000  # RELIANCE, flat at 1000 except the spans below

SPANS = {
    (time(11, 0), time(11, 5)): 1010,  # the highest price after the long's 10:00 exit
    (time(13, 0), time(13, 5)): 990,  # the lowest price after the short's 12:00 exit
}

# The words, typed from the D9 request (comment 18573), not read back from the template.
# Changed by hand for the desk terms (comment 18608, signed in 18609): the definition is unchanged.
HEADING = "Post-exit excursion"
EXPLAINER = "How far the price moved in your favour after you exited, to that session's close."
NO_BARS_LINE = "have no minute bars for the rest of their session, so nothing to show for them."
CAPTION = "The trades with the largest post-exit excursion, before charges"
NOT_WORKED_OUT_LINE = "Post-exit excursion is still to be worked out for"


def day(day_: date, closes: dict[tuple[time, time], int]) -> list[bytes]:
    t, stop, out = datetime.combine(day_, time(9, 15)), datetime.combine(day_, time(15, 30)), []
    while t < stop:
        c = next((v for (a, b), v in closes.items() if a <= t.time() < b), P)
        out.append(f"{t:%Y-%m-%d %H:%M:%S},{c},{c},{c},{c},10\n".encode())
        t += timedelta(minutes=1)
    return out


@pytest.fixture()
def prices(tmp_path):
    store = ds.DayStore(tmp_path / "RELIANCE", "RELIANCE")
    store.put(MON, HEADER, day(MON, SPANS))
    store.save(
        serves=("RELIANCE",),
        source="made up for a test",
        roll="",
        clock=ms.CLOCK,
        interval="1 minute",
        built=date(2026, 3, 20),
    )
    return L.Prices(data_dir=tmp_path)


def at(hh: int, mm: int) -> datetime:
    return datetime(MON.year, MON.month, MON.day, hh, mm, tzinfo=IST)


def stock(trip_id, direction, entry, exit_, exit_price, quantity):
    return BF.Position(
        trip_id=trip_id,
        legs=(
            BF.Leg(
                exchange="NSE",
                symbol="RELIANCE",
                segment="EQ",
                direction=direction,
                option_type=None,
                strike=None,
                quantity=quantity,
                expiry=None,
                entry_ts=entry,
                exit_ts=exit_,
                exit_price=Decimal(exit_price),
            ),
        ),
    )


# ---------- gate 3: every figure is the hand-worked one ----------


def test_a_long_is_the_highest_price_after_his_exit_less_his_exit_price_times_quantity(prices):
    # Bought, sold at 1002 at 10:00. Highest after: 1010 (11:00-11:05). (1010 - 1002) x 10 = 80.
    got = LOT.of_position(stock("long", "LONG", at(9, 30), at(10, 0), "1002", 10), prices)
    assert got == LOT.Left(rupees=Decimal(80), reason=None)


def test_a_short_is_his_exit_price_less_the_lowest_price_after_times_quantity(prices):
    # Sold, bought back at 998 at 12:00. Lowest after: 990 (13:00-13:05). (998 - 990) x 5 = 40.
    got = LOT.of_position(stock("short", "SHORT", at(11, 30), at(12, 0), "998", 5), prices)
    assert got == LOT.Left(rupees=Decimal(40), reason=None)


def test_a_price_that_never_went_his_way_again_is_zero_never_below(prices):
    # Sold at 1020 at 14:00; every bar after is 1000. 1000 - 1020 is below 0, so 0.
    got = LOT.of_position(stock("flat", "LONG", at(13, 30), at(14, 0), "1020", 3), prices)
    assert got == LOT.Left(rupees=Decimal(0), reason=None)


def test_the_window_ends_at_that_sessions_close_and_never_reads_another_day(prices):
    # Exited at 15:29: the window is empty (15:30 is the close), so nothing moved after: 0.
    got = LOT.of_position(stock("late", "LONG", at(15, 0), at(15, 29), "990", 1), prices)
    assert got == LOT.Left(rupees=Decimal(0), reason=None)


# ---------- gate 4: no bars, no figure, and one line why ----------


def test_an_option_has_no_bars_of_its_own_so_no_figure(prices):
    option = BF.Position(
        trip_id="opt",
        legs=(
            BF.Leg(
                exchange="NSE",
                symbol="NIFTY",
                segment="OPT",
                direction="LONG",
                option_type="CE",
                strike=Decimal(22000),
                quantity=75,
                expiry=date(2026, 3, 26),
                entry_ts=at(9, 20),
                exit_ts=at(9, 30),
                exit_price=Decimal("120"),
            ),
        ),
    )
    got = LOT.of_position(option, prices)
    assert got.rupees is None and got.reason == LOT.NO_BARS
    assert LOT.NO_BARS == "No minute bars for this trade, so nothing to show"


def test_a_stock_day_not_in_the_store_has_no_figure(prices):
    other_day = datetime(2026, 3, 3, 10, 0, tzinfo=IST)
    got = LOT.of_position(
        stock("missing", "LONG", other_day, other_day + timedelta(minutes=5), "1000", 1), prices
    )
    assert got.rupees is None and got.reason == LOT.NO_BARS


# ---------- the page reads what the job stored ----------


def row(left: str | None, reason: str | None = None) -> dict:
    return {
        "underlying": "RELIANCE",
        "reason": None,
        "took": None,
        "after_exit": (),
        "left": None if left is None else Decimal(left),
        "left_reason": reason,
    }


def trip(trip_id: str, day_: str, symbol: str = "RELIANCE") -> SimpleNamespace:
    return SimpleNamespace(trip_id=trip_id, trading_day=day_, symbol=symbol, net=Decimal(1))


def test_the_total_covers_only_the_trades_with_a_figure_and_counts_the_rest():
    ctx = {
        "trips": [
            trip("a", "2026-03-02"),
            trip("b", "2026-03-02"),
            trip("c", "2026-03-03"),
            trip("d", "2026-03-03", symbol="NIFTY 26MAR 22000 CE"),
            trip("e", "2026-03-04"),
        ],
        "bars_after_close": {
            "a": row("80"),
            "b": row("40"),
            "c": row("0"),
            "d": row(None, LOT.NO_BARS),
            # "e" has no stored row: its import's figures aren't worked out yet
        },
    }
    v = ACL.left_view(ctx)
    assert v["total"] == Decimal(120)  # 80 + 40 + 0, worked by hand
    assert v["with_figure"] == 3
    assert v["no_bars"] == 1
    assert v["not_worked_out"] == 1
    assert [r["trip_id"] for r in v["rows"]] == ["a", "b", "c"]  # most first
    assert v["rows"][0]["href"] == "/mirror/day/2026-03-02"


def test_the_section_says_the_signed_words_and_never_calls_it_a_loss(client, monkeypatch):
    stored = row("80")

    class Every(dict):
        def get(self, key, default=None):
            return stored

    monkeypatch.setattr(ACL, "load", lambda sess, imp: Every(any=stored))  # non-empty
    text = client.get("/mirror/fact/after-close").text
    section = text.split('id="post-exit-excursion"', 1)[1].split("</section>", 1)[0]
    for words in (HEADING, EXPLAINER, CAPTION, "before charges"):
        assert words in section, words
    lowered = section.lower()
    for word in ("loss", "mistake", "cost", "would have", "should have", "missed"):
        assert word not in lowered, word
    assert 'class="num"' in section  # every rupee is a Figure, marked as a number


def test_a_trade_with_no_bars_is_said_in_one_line(client, monkeypatch):
    stored = row(None, LOT.NO_BARS)

    class Every(dict):
        def get(self, key, default=None):
            return stored

    monkeypatch.setattr(ACL, "load", lambda sess, imp: Every(any=stored))  # non-empty
    text = client.get("/mirror/fact/after-close").text
    section = text.split('id="post-exit-excursion"', 1)[1].split("</section>", 1)[0]
    assert NO_BARS_LINE in section
    assert CAPTION not in section  # no figure, so no table of figures


def test_it_is_never_on_home(client):
    assert HEADING not in client.get("/").text
    assert HEADING not in client.get("/mirror").text


# ---------- the job stores it; the column is there on a fresh database ----------


def test_the_job_keeps_the_exit_price_on_each_leg():
    assert "exit_price" in {f.name for f in BF.Leg.__dataclass_fields__.values()}


def test_the_migration_adds_the_columns_on_a_fresh_database(tmp_path):
    from services.production.db.session import make_engine, run_migrations

    e = make_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    run_migrations(e)
    columns = {c["name"] for c in inspect(e).get_columns("bar_trade_figure")}
    assert {"left_on_table", "left_reason"} <= columns


def test_the_migration_imports_no_live_code():
    source = next(Path("migrations/versions").glob("*_left_on_table.py")).read_text(
        encoding="utf-8"
    )
    assert "services." not in source


# ---------- gate 1: the signed definition is in the definitions ----------


def test_the_definition_is_in_the_definitions_file_as_signed():
    text = Path("docs/product/definitions_v1.md").read_text(encoding="utf-8")
    assert "## 14. Post-exit excursion and Exit capture" in text
    for line in (
        "(the highest bar high in that window − his exit price) × his quantity",
        "(his exit price − the lowest bar low in that window) × his quantity",
        "No minute bars for this trade, so nothing to show",
        "Rupees before charges",
    ):
        assert line in text, line


def test_a_trade_not_worked_out_yet_is_said_without_the_pages_own_state_words(client):
    """The page's state label "Not worked out yet" belongs to the whole fact; this section says
    its own line (comment 18581), so a page with too few trades never reads as unworked."""
    text = client.get("/mirror/fact/after-close").text
    section = text.split('id="post-exit-excursion"', 1)[1].split("</section>", 1)[0]
    assert NOT_WORKED_OUT_LINE in section
    assert "Not worked out yet" not in section
