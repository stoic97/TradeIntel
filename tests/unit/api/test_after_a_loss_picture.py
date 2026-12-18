"""TICKET-1226: the top of chapter 3 sets "after a loss" beside "after a win" in one picture.

Three rows: minutes to his next trade (median), lots in his next trade (average), and how often he
went the same way again. Nothing here is counted anew: each figure is read against its own fact
page as rendered, and against the hand-worked values below. Every trade is made up.

FULL, 30 days alike, worked by hand before the run:
  t1  bought call, 1 lot,  09:15-09:30, loses.
  t2  opens 09:34, 4 minutes after t1 (a loss), 3 lots, wins, closes 09:40. On 20 of the days it
      is a bought call (the same way as t1), on 10 a bought put (the other way).
  t3  opens 09:50, 10 minutes after t2 (a win), 1 lot, always a bought put, loses; nothing after.
      It is the same way as t2 on the 10 put days and the other way on the 20 call days.
  After a loss: 30 trades, median 4 minutes, 3 lots, the same way 20 of 30 = 67 of 100.
  After a win:  30 trades, median 10 minutes, 1 lot, the same way 10 of 30 = 33 of 100.
  Lots print to one decimal, as "Your size after a loss" prints them: 3.0 and 1.0.
ONE_SIDED: the same 30 days with t3 on the first 5 only. After a loss 30, after a win 5: the
  minimum of each page is 30, so the loss side is big enough and the win side is not.
"""

from __future__ import annotations

import re

import pytest

from services.production.api import charts
from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from tests.helpers.scope_chapters import IMP, chapter_page, trips_from
from tests.helpers.scope_facts import fact_page
from tests.helpers.what_you_do_next import PAIRS, demo_client, leg, trip


def record(days: int = 30, third_on: int = 30) -> list:
    out = []
    for i in range(days):
        day = f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}"
        same = i % 3 != 2  # 20 of 30
        out.append(trip(f"d{i}a", day, "09:15", "09:30", -100))
        out.append(
            trip(
                f"d{i}b", day, "09:34", "09:40", 50, leg("CE" if same else "PE", "Buy", 50), lots=3
            )
        )
        if i < third_on:
            out.append(trip(f"d{i}c", day, "09:50", "09:55", -10, leg("PE", "Buy", -10)))
    return out


FULL = record()
ONE_SIDED = record(third_on=5)
ROWS = ("back-in", "size", "same-way")


def block(html: str) -> str:
    found = re.search(r'<section class="next-move".*?</section>', html, re.DOTALL)
    assert found, "chapter 3 has no picture of after a loss beside after a win"
    return found.group(0)


def text(html: str) -> str:
    out = " ".join(re.sub(r"<[^>]+>", " ", html).split()).replace("&#39;", "'")
    return re.sub(r" ([,.;:])", r"\1", out)


def side(html: str, key: str, which: str) -> str:
    found = re.search(
        rf'<div class="next-move__side" data-row="{key}" data-side="{which}">.*?</div>',
        block(html),
        re.DOTALL,
    )
    assert found, (key, which)
    return found.group(0)


# ---------- gate 1: one picture, three rows, both figures ----------


@pytest.mark.parametrize(
    "key, loss, other",
    [
        ("back-in", "4 minutes", "10 minutes"),
        ("size", "3.0 lots", "1.0 lots"),
        ("same-way", "67 of 100", "33 of 100"),
    ],
)
def test_each_row_prints_both_hand_worked_figures(key, loss, other):
    page = chapter_page(3, FULL)
    assert text(side(page, key, "loss")) == f"After a loss {loss}"
    label = "After a win or a flat trade" if key == "back-in" else "After a win"
    assert text(side(page, key, "other")) == f"{label} {other}"


def test_it_is_at_the_top_of_chapter_three_and_the_cards_stay():
    page = chapter_page(3, FULL)
    assert page.index('class="next-move"') < page.index('class="story-list"')
    assert page.count('<a class="story-card') == len(S.chapter(3).facts)


@pytest.mark.parametrize("n", [1, 2, 4])
def test_no_other_chapter_has_it(n):
    assert 'class="next-move"' not in chapter_page(n, FULL)


def widths(drawn: str, cls: str) -> list[float]:
    return [float(w) for w in re.findall(rf'class="{cls}[^>]*? width="([\d.]+)"', drawn)]


def test_the_wait_is_a_line_from_one_trade_to_the_next_on_one_scale():
    """4 minutes is 4/10 of the line 10 minutes draws: the longer wait fills the row."""
    page = chapter_page(3, FULL)
    loss, win = (widths(side(page, "back-in", w), "ch-wait")[0] for w in ("loss", "other"))
    assert win == charts.PAIR_W - 2 * charts.PAIR_END
    assert loss / win == pytest.approx(0.4, abs=0.01)
    said = text(block(page))
    assert "that trade closed" in said and "your next one opened" in said, "the two ends are named"


def test_lots_are_boxes_he_can_count():
    page = chapter_page(3, FULL)
    assert len(widths(side(page, "size", "loss"), "ch-lot")) == 3
    assert len(widths(side(page, "size", "other"), "ch-lot")) == 1


def test_the_same_way_again_is_ten_cells_out_of_a_hundred():
    page = chapter_page(3, FULL)
    for which, filled in (("loss", 20 / 30), ("other", 10 / 30)):
        drawn = side(page, "same-way", which)
        assert drawn.count('class="ch-cell-edge"') == 10
        cell = charts.PAIR_W / 10 - charts.CELL_GAP
        assert sum(widths(drawn, "ch-tenth")) == pytest.approx(filled * 10 * cell, abs=0.5)


# ---------- gate 2: rows open their pages; under the minimum, hatched and "too few" ----------


@pytest.mark.parametrize("key", ROWS)
def test_each_row_opens_its_fact_page(key):
    found = block(chapter_page(3, FULL))
    assert f'<a class="link" href="{S.fact_href(key)}">' in found


@pytest.mark.parametrize("key", ROWS)
def test_every_figure_opens_its_trades(key):
    page = chapter_page(3, FULL)
    other = "win-or-level" if key == "back-in" else "win"
    for which, after in (("loss", "loss"), ("other", other)):
        href = S.see_all_href(key, after=after).replace("&", "&amp;")
        assert f'href="{href}"' in side(page, key, which)


@pytest.mark.parametrize("key", ROWS)
@pytest.mark.parametrize("which", ["loss", "other"])
def test_a_thin_group_is_hatched_and_says_too_few(key, which):
    drawn = side(chapter_page(3, PAIRS), key, which)
    assert "chart__hatch" in drawn
    assert not re.search(r'class="ch-(wait|lot|tenth|bar)', drawn), "no shape to read as a zero"
    assert "too few" in text(drawn)


def test_a_thin_same_way_row_keeps_the_counts_its_page_prints():
    # PAIRS, worked in tests/helpers/what_you_do_next.py: 1 of 2 after a loss, 0 of 1 after a win.
    page = chapter_page(3, PAIRS)
    assert "1 of 2" in text(side(page, "same-way", "loss"))
    assert "0 of 1" in text(side(page, "same-way", "other"))


def test_one_thin_side_leaves_the_two_uncompared_as_the_page_does():
    """Back in and same way compare nothing until both groups hold 30; lots are per group."""
    page = chapter_page(3, ONE_SIDED)
    assert text(side(page, "back-in", "loss")) == "After a loss 30 trades, not compared"
    assert text(side(page, "back-in", "other")) == ("After a win or a flat trade too few: 5 trades")
    assert text(side(page, "same-way", "loss")) == "After a loss 20 of 30, not compared"
    assert text(side(page, "size", "loss")) == "After a loss 3.0 lots"
    assert "too few: 5 trades" in text(side(page, "size", "other"))
    for key in ("back-in", "same-way"):
        assert "chart__hatch" in side(page, key, "loss"), "not compared, so no bar either"


def test_the_key_to_the_wait_line_shows_only_beside_a_drawn_line():
    assert "your next one opened" in text(block(chapter_page(3, FULL)))
    assert "your next one opened" not in text(block(chapter_page(3, PAIRS)))


def test_a_record_with_no_next_trade_draws_no_empty_picture():
    assert 'class="next-move"' not in chapter_page(3, trips_from([100, -200, 300]))


# ---------- gate 3: the fact page's own figures, ink, and a text table ----------


def test_the_figures_are_the_ones_the_fact_pages_print():
    page = chapter_page(3, FULL)
    back = text(fact_page("back-in", FULL))
    assert "After a loss your next trade came a median 4 minutes later" in back
    assert "after a win or a flat trade, 10." in back
    size = text(fact_page("size", FULL))
    same = text(fact_page("same-way", FULL))
    assert "the same way 67 of 100 times; after a win, 33 of 100." in same
    figs = SF.facts(SF.record_context(FULL), IMP)
    assert [str(g["mean"]) for g in figs["size"]["groups"]] == ["3", "1"]
    assert "After a loss 30 3.0" in size and "After a win 30 1.0" in size
    for figure in ("4 minutes", "10 minutes", "3.0 lots", "1.0 lots", "67 of 100", "33 of 100"):
        assert figure in text(block(page))


def test_the_rows_are_ink_and_never_a_rupee_colour():
    found = block(chapter_page(3, FULL))
    assert not re.search(r"--gain|--loss|gain-\d|loss-\d", found), "colour belongs to rupees alone"
    assert "₹" not in found


def test_the_picture_carries_its_figures_as_a_table():
    found = re.search(r"<table.*?</table>", block(chapter_page(3, FULL)), re.DOTALL)
    assert found
    said = text(found.group(0))
    assert "Minutes to your next trade After a loss 4" in said
    assert "Minutes to your next trade After a win or a flat trade 10" in said
    assert "Lots in your next trade After a loss 3.0" in said
    assert "Went the same way again After a win 33 of 100" in said


# ---------- what must never be here ----------

FORBIDDEN = (
    "fast",
    "slow",
    "good",
    "bad",
    "because",
    "revenge",
    "impuls",
    "emotion",
    "should",
    "better",
    "worse",
    "cost",
    "bigger",
    "sooner",
    "quick",
)


@pytest.mark.parametrize("trades", [FULL, PAIRS, ONE_SIDED], ids=["full", "thin", "one-sided"])
def test_it_names_no_cause_no_direction_and_no_verdict(trades):
    said = text(block(chapter_page(3, trades))).lower()
    assert [w for w in FORBIDDEN if w in said] == []


def test_the_route_draws_it_for_the_demo_trader():
    html = demo_client().get("/mirror/chapter/3").text
    found = block(html)
    assert found.count("next-move__side") == 6
    assert not re.search(r"<a [^>]*>(?:(?!</a>).)*<a ", found, re.DOTALL), "no link inside a link"


# ---------- the drawings on odd numbers (pure functions) ----------


def test_a_part_lot_is_a_part_box_and_close_averages_look_close():
    assert widths(str(charts.lot_boxes(1.3, 1.3, "ink")), "ch-lot") == [
        charts.LOT,
        pytest.approx(0.3 * charts.LOT, abs=0.1),
    ]
    a, b = (sum(widths(str(charts.lot_boxes(v, 1.3, "ink")), "ch-lot")) for v in (1.3, 1.2))
    assert a - b == pytest.approx(0.1 * charts.LOT, abs=0.1), "a tenth of a lot is a tenth of a box"


def test_more_lots_than_a_phone_can_hold_become_bars_in_both_groups():
    big, small = (str(charts.lot_boxes(v, 25, "ink")) for v in (25, 2))
    assert "ch-lot" not in big + small
    assert widths(big, "ch-bar")[0] == charts.PAIR_W
    assert widths(small, "ch-bar")[0] == pytest.approx(charts.PAIR_W * 2 / 25, abs=0.1)


def test_two_short_waits_are_not_blown_up_to_fill_the_row():
    """1 minute against 2 is drawn on a scale of at least ten minutes."""
    one, two = (widths(str(charts.wait_line(v, 2, "ink")), "ch-wait")[0] for v in (1, 2))
    span = charts.PAIR_W - 2 * charts.PAIR_END
    assert two == pytest.approx(span * 2 / charts.SHORTEST_SCALE, abs=0.1)
    assert one < two


def test_a_rate_of_nought_and_a_rate_of_a_hundred_are_drawn():
    assert widths(str(charts.tenths(0, "ink")), "ch-tenth") == []
    assert len(widths(str(charts.tenths(100, "ink")), "ch-tenth")) == 10


def test_52_and_49_of_a_hundred_look_close_and_not_the_same():
    a, b = (sum(widths(str(charts.tenths(v, "ink")), "ch-tenth")) for v in (52, 49))
    assert 0 < a - b < charts.PAIR_W * 0.04
