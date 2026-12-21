"""The Scope's map (api/scope_map.py): the chapters, the links, the trades behind each fact.

Run on the Mirror's 40-trade contract fixture, through the same record_context the
pages read, so a list here is the list a page will show.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from services.production.api import formatting
from services.production.api import scope_map as S
from services.production.api.scope_facts import record_context
from services.production.mirror import metrics as mx
from tests.unit.api.templating import template_env
from tests.unit.mirror.wording import mirror_sentences

TRIPS = mx.load_trips(json.loads(Path("tests/fixtures/mirror_contract/main.json").read_text()))


CTX = record_context(TRIPS)


# ---------- The map ----------


def test_the_chapters_and_facts_are_the_handoffs():
    """Handoff section 4 in slice order, with strike rate and hold time as one fact and the
    share as a line on worst days."""
    assert [(c.number, c.name, [f.key for f in c.facts]) for c in S.CHAPTERS] == [
        (
            1,
            "Where your results came from",
            ["hidden", "worst-days", "best-days", "money", "charges"],
        ),
        # Changed by hand: How long you held and Your strikes and expiries join chapter 2 after
        # the clock (their D9 words).
        (2, "Your patterns", ["math", "run", "clock", "held", "strikes", "before", "after"]),
        (
            3,
            "Your behaviour",
            ["down", "size", "back-in", "same-way", "next-day", "busiest", "after-close"],
        ),
        (4, "What we read", ["unread", "risk", "not-told"]),
    ]
    assert [c.feedback for c in S.CHAPTERS] == [True, True, True, False]  # 4 is the honest close


def test_every_fact_has_a_chart_the_geometry_draws():
    # The hold and strike charts stay in the geometry, pinned there, with no fact drawing them.
    # After you clicked and After you closed are not kit charts, which CHARTS holds to the kit's
    # JavaScript byte for byte; each one's own module draws it in the kit's shape.
    from services.production.api import after_clicked, after_closed
    from services.production.api import scope_geometry as G

    # The minute before you bought (899) is counts and words: it draws no chart at all. How long
    # you held draws its rows in its own template, and Your strikes and expiries draws two tables
    # in its own, so neither is a kit chart either.
    # Your best trading days is drawn by charts.ten_days_chart, not by the kit.
    assert {f.chart for f in S.FIGURES.values()} - {
        "after",
        "after-close",
        "before",
        "held",
        "strikes",
        "best",
    } <= set(G.CHARTS)
    assert "before" not in G.CHARTS and "held" not in G.CHARTS and "strikes" not in G.CHARTS
    assert "after" not in G.CHARTS and callable(after_clicked.geometry)
    assert "after-close" not in G.CHARTS and callable(after_closed.geometry)


def test_every_fact_title_is_a_heading_the_mirror_already_uses():
    """Handoff 6: the Mirror's own headings, word for word."""
    mirror = mirror_sentences()
    for f in S.FACTS.values():
        if f.key in (
            "share",
            "math",
            "run",
            "busiest",
            "hidden",
            "size",
            "charges",
            "after",
            "before",
            "back-in",
            "same-way",
            "next-day",
            "after-close",
            "held",
            "strikes",
            "best-days",
        ):
            continue  # told inside another section's sentences, or a new title (D9)
        assert f.title in mirror, f.key


def test_a_fact_knows_its_chapter_and_place():
    assert S.chapter_of("clock") == (S.CHAPTERS[1], 2)
    with pytest.raises(KeyError):
        S.chapter_of("nope")
    with pytest.raises(KeyError):
        S.chapter(5)


def test_every_old_dwell_key_maps_to_a_fact():
    assert set(S.OLD_DWELL_LINES.values()) <= set(S.FACTS)


# ---------- Links ----------


def test_the_links_carry_the_transition_that_brought_the_page():
    assert S.home_href() == "/mirror"
    assert S.home_href(tap=2) == "/mirror?enter=out&tap=2"
    assert S.chapter_href(2, from_home=True) == "/mirror/chapter/2?enter=in&tap=2"
    assert S.chapter_href(2, fact=3) == "/mirror/chapter/2?enter=back&fact=3"
    assert S.chapter_href(2) == "/mirror/chapter/2"
    assert S.fact_href("run") == "/mirror/fact/run?enter=lens"
    assert S.fact_href("run", lens=False) == "/mirror/fact/run"


# ---------- The trades behind each fact ----------


@pytest.mark.parametrize("key", list(S.FACTS))
def test_the_trades_behind_a_fact_are_in_the_order_they_were_opened(key):
    shown = S.trades_behind(key, CTX)
    assert shown == sorted(shown, key=lambda t: TRIPS.index(t))


def test_the_worst_days_and_their_share_list_every_trade_on_those_five_days():
    days = {d.trading_day for d in CTX["worst_days"].days}
    shown = S.trades_behind("worst-days", CTX)
    assert {t.trading_day for t in shown} == days
    assert len(shown) == sum(d.trips for d in CTX["worst_days"].days)
    assert S.trades_behind("share", CTX) == shown


def test_where_the_money_came_from_is_ten_trades():
    assert len(S.trades_behind("money", CTX)) == 10


def test_trading_on_while_down_lists_the_condition_trades():
    shown = S.trades_behind("down", CTX)
    assert [t.trip_id for t in shown] == CTX["two_losses"].condition_trip_ids
    assert len(shown) == CTX["two_losses"].condition


def test_the_longest_losing_run_lists_the_run():
    """B3: a new list. Every trade in it lost, and there are run.length of them."""
    shown = S.trades_behind("run", CTX)
    assert len(shown) == CTX["run"].length and all(t.is_loss for t in shown)


def test_the_busiest_day_lists_every_trade_on_it():
    """B3: a new list, as many trades as the busiest day had."""
    shown = S.trades_behind("busiest", CTX)
    assert {t.trading_day for t in shown} == {CTX["days"].busiest_day}
    assert len(shown) == CTX["days"].busiest_trips


@pytest.mark.parametrize("key", ["math", "clock", "risk"])
def test_a_fact_about_every_trade_lists_every_trade(key):
    """B3 for strike rate: winners and losers are every trade, so all of them."""
    assert S.trades_behind(key, CTX) == TRIPS


@pytest.mark.parametrize("key", ["unread", "not-told"])
def test_the_close_lists_no_trades(key):
    assert S.trades_behind(key, CTX) == []


# ---------- Groups ----------


@pytest.mark.parametrize("key", [k for k in S.FACTS if k not in ("unread", "not-told")])
def test_the_groups_hold_every_trade_behind_the_fact_once(key):
    listed = [t["number"] for g in S.groups(key, CTX) for t in g["trades"]]
    assert sorted(listed) == sorted(TRIPS.index(t) + 1 for t in S.trades_behind(key, CTX))
    for g in S.groups(key, CTX):
        assert g["trade_count"] == len(g["trades"])
        assert g["net"] == sum(t["net"] for t in g["trades"])


def test_most_facts_group_by_trading_day():
    titles = [g["title"] for g in S.groups("worst-days", CTX)]
    days = sorted(d.trading_day for d in CTX["worst_days"].days)
    assert titles == [f"Day {i} · {formatting.day(d)}" for i, d in enumerate(days, start=1)]


def test_the_outcome_facts_group_by_how_a_trade_ended():
    got = {g["title"]: g["trade_count"] for g in S.groups("math", CTX)}
    assert got == {
        k: v
        for k, v in {
            "Winners": CTX["strike"].wins,
            "Losers": CTX["strike"].losses,
            "Finished level": CTX["strike"].scratches,
        }.items()
        if v
    }


def test_the_clock_groups_by_the_hour_opened():
    got = [(g["title"], g["trade_count"]) for g in S.groups("clock", CTX)]
    assert got == [(f"{h.hour:02d}:00", h.trips) for h in CTX["hours"]]


def test_risk_groups_by_what_a_trade_was_measured_against():
    got = Counter({g["title"]: g["trade_count"] for g in S.groups("risk", CTX)})
    assert sum(got.values()) == len(TRIPS)
    assert set(got) <= {title for title, _ in S.RISK_SOURCES}


def test_a_trade_is_drawn_from_its_entry_to_its_exit():
    t = TRIPS[0]  # 09:30 to 10:00 on 01 Sep
    got = S.trade(t, 1)
    assert (got["day"], got["time_in"], got["time_out"], got["held_seconds"]) == (
        "01 Sep 2026",
        "09:30",
        "10:00",
        1800,
    )
    assert got["fill_minutes"] == [0, 30] and got["fills"] == []


def test_a_trade_without_fills_has_no_fills_table():
    env = template_env({"p.html": '{% from "_components.html" import trades %}{{ trades(g) }}'})
    html = env.get_template("p.html").render(g=S.groups("money", CTX))
    assert html.count('<article class="trade">') == 10
    assert "fills" not in html


def test_a_day_is_written_with_its_year():
    assert formatting.day("2026-09-07") == "07 Sep 2026"
    assert formatting.day("2026-12-31") == "31 Dec 2026"
