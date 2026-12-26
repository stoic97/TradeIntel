"""Ticket 1315: his year in review, private, at /year/{year}.

Every figure below is worked by hand from the made-up year in ``YEAR`` before any code ran; the
page's words are the ones D9-signed on the ticket (comments 18640 and 18641, 18644 and 18645). Nothing here
compares him with anyone, and the page has no way to share it.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from services.production.api import trade_list as TL
from services.production.api import year_view as YV
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from tests.helpers.drawn_record import trip

SIGNED = ("18640", "18641", "18644", "18645")


def row(i: int, day: str, at: str, net: str, gross: str | None = None) -> dict:
    return {
        "trip_id": f"t{i}",
        "symbol": "NIFTY",
        "trading_day": day,
        "entry_ts": f"{day}T{at}:00+05:30",
        "exit_ts": f"{day}T{at[:2]}:5{i % 10}:00+05:30",
        "holding_seconds": 60,
        "net": net,
        "lots": 1,
        "risk_unit_source": "declared_budget",
        "gross": gross,
    }


# A made-up year. 2026: five trades; one 2025 trade that must not count.
YEAR = mx.load_trips(
    [
        row(1, "2025-12-30", "11:00", "5"),
        row(2, "2026-01-05", "09:20", "10", "12"),
        row(3, "2026-01-06", "10:05", "-4", "-3"),
        row(4, "2026-03-02", "10:30", "-6", "-5"),
        row(5, "2026-03-03", "10:40", "3"),
        row(6, "2026-05-04", "14:10", "2"),
    ]
)


# ---------- gate 4: the figures, against the hand-worked year ----------


def test_the_year_counts_only_its_own_trades():
    """By hand: 2026 has trades 2-6. Net 10 - 4 - 6 + 3 + 2 = 5."""
    review = YV.build(YEAR, 2026, charges=Decimal("3"))
    assert review.trades == 5
    assert review.net == Decimal("5")
    assert review.charges == Decimal("3")


def test_months_that_made_money_count_out_of_the_months_he_traded():
    """By hand: January 10 - 4 = 6, March -6 + 3 = -3, May 2. Made money: January and May."""
    review = YV.build(YEAR, 2026)
    assert (review.months_made, review.months_traded) == (2, 3)
    # Changed by hand for the exact month words (19 Dec): best and worst are now high and low,
    # each with its label; this year has gains and losses, so the labels are best and worst.
    assert (review.high, review.high_label) == (YV.Month("2026-01", Decimal("6")), "best")
    assert (review.low, review.low_label) == (YV.Month("2026-03", Decimal("-3")), "worst")


def test_one_month_has_its_own_line_and_no_pair():
    """Changed by hand for the exact month words (19 Dec): one month traded is shown on its own
    line, never as a "best month"."""
    review = YV.build(YEAR, 2025)
    assert review.only == YV.Month("2025-12", Decimal("5"))
    assert review.high is None and review.low is None


def test_the_busiest_hour_is_the_hour_he_opened_most_in():
    """By hand: opened at 09, 10, 10, 10 and 14. Busiest: 10, with three trades."""
    assert YV.build(YEAR, 2026).busiest == YV.Hour(10, 3)


def test_a_tie_for_busiest_goes_to_the_earlier_hour():
    tied = mx.load_trips([row(1, "2026-02-02", "13:00", "1"), row(2, "2026-02-03", "09:30", "1")])
    assert YV.build(tied, 2026).busiest == YV.Hour(9, 1)


def test_the_max_drawdown_line_reads_fall_from_peak():
    """By hand, in exit order: running net 10, 6, 0, 3, 5. The peak is 10; the deepest fall is
    10, to 0; never back at 10. The figure is ``metrics.fall_from_peak``, on main, read plainly."""
    fall = YV.build(YEAR, 2026).drawdown
    assert fall == mx.fall_from_peak(YV.of_year(YEAR, 2026))
    assert fall.amount == Decimal("10")
    assert fall.back_day is None


def test_rule_adherence_and_max_drawdown_are_plain_imports():
    """Both are on main (review of 21 Dec): no optional import, no "if the code exists"."""
    from pathlib import Path

    from services.production.api import routes_mirror
    from services.production.rules import rule_adherence

    assert YV.rule_adherence is rule_adherence
    for module in (YV, routes_mirror):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "importlib" not in source and "ImportError" not in source, module.__name__
    assert "getattr(mx" not in Path(YV.__file__).read_text(encoding="utf-8")


def held(i: int, opened: str, closed: str, net: str) -> dict:
    """A position opened on one day and closed on a later one."""
    out = row(i, opened, "11:00", net)
    out["exit_ts"] = f"{closed}T11:30:00+05:30"
    return out


# The same-day year of YEAR, with two positions held past the day mixed in.
WITH_HELD = mx.load_trips(
    [
        *[
            row(i, d, a, n, g)
            for i, d, a, n, g in (
                (2, "2026-01-05", "09:20", "10", "12"),
                (3, "2026-01-06", "10:05", "-4", "-3"),
                (4, "2026-03-02", "10:30", "-6", "-5"),
                (5, "2026-03-03", "10:40", "3", None),
                (6, "2026-05-04", "14:10", "2", None),
            )
        ],
        held(7, "2026-03-04", "2026-03-06", "100"),
        held(8, "2026-07-01", "2026-07-03", "50"),
    ]
)


def test_months_that_made_money_count_same_day_trades_only():
    """Review of 21 Dec: a held position is never in the months line (the 1262 bug). By hand:
    March's same-day trades are -6 + 3 = -3; a held +100 opened in March would make it +97,
    and a held +50 opened in July would add a month. Same-day only: still 2 of 3."""
    review = YV.build(WITH_HELD, 2026)
    assert (review.months_made, review.months_traded) == (2, 3)


def test_the_years_months_that_made_money_are_your_numbers_figure():
    """One figure on every page (1262): on a record that is all one year, the year's months line
    prints the N and M of Your numbers' "Months that made money" tile. By hand, as above: 2 of 3,
    the held +100 in March and the held +50 in July in neither page's count."""
    from services.production.api import numbers as N

    review = YV.build(WITH_HELD, 2026)
    tile = N.build(WITH_HELD, {}, gross=True)["tiles"]["months"]
    assert (review.months_made, review.months_traded) == (tile["made"], tile["of"]) == (2, 3)


def test_rule_adherence_needs_rules_he_set():
    assert YV.build(YEAR, 2026, rules=None).adherence is None
    assert YV.build(YEAR, 2026, rules=[]).adherence is None


def test_rule_adherence_counts_the_years_governed_trades():
    from datetime import UTC, datetime

    from services.production.rules import adherence as A

    rule = A.Rule(
        1,
        "most_trades",
        1,
        datetime(2025, 1, 1, tzinfo=UTC),
        "2025-01-01",
        None,
        "At most 1 trade in a day",
    )
    reckoned = YV.build(YEAR, 2026, rules=[rule]).adherence
    assert (reckoned.governed, reckoned.kept, reckoned.broke) == (5, 5, 0)


def test_a_year_with_no_trades_has_nothing():
    review = YV.build(YEAR, 2024)
    assert review.trades == 0 and review.high is None and review.only is None
    assert review.busiest is None


# ---------- gate 2: home links to it in the first fourteen days of January ----------


@pytest.mark.parametrize(
    ("on", "linked"),
    [
        (date(2027, 1, 1), 2026),
        (date(2027, 1, 14), 2026),
        (date(2027, 1, 15), None),
        (date(2026, 12, 19), None),
        (date(2025, 1, 5), None),  # he traded nothing in 2024
    ],
)
def test_home_links_to_the_year_just_ended_for_fourteen_days(on, linked):
    assert YV.home_link_year(YEAR, on) == linked


# ---------- each line opens its trades ----------


def test_a_month_filter_reads_the_month_a_trade_was_opened():
    month = next(f for f in TL.FILTERS if f.name == "month")
    assert month.quiet and month.only == frozenset({"risk"})
    assert month.choices(YEAR[2], {}) == [("2026-01", "2026-01", "January 2026")]


def test_links_go_to_the_full_list_chosen_to_the_year():
    assert YV.list_href(2026) == "/mirror/fact/risk/trades?year=2026"
    assert YV.list_href(2026, month="2026-03") == "/mirror/fact/risk/trades?year=2026&month=2026-03"
    assert YV.charges_href(2026) == "/mirror/fact/charges/trades?year=2026"


# ---------- gates 1 and 3: the page, behind sign-in, with no way to share ----------


def _first_year(engine) -> int:
    with make_session(engine) as sess:
        first = sess.scalar(select(func.min(m.Trip.trading_day)))
    return int(str(first)[:4])


def test_a_signed_out_visitor_is_sent_to_sign_in(client, engine):
    year = _first_year(engine)
    client.cookies.clear()
    response = client.get(f"/year/{year}", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_his_year_shows_every_line_and_no_way_to_share_it(client, engine):
    year = _first_year(engine)
    html = client.get(f"/year/{year}").text
    assert YV.TITLE.format(year=year) in html
    assert YV.INTRO.format(year=year) in html
    for key in ("trades", "months", "hour"):
        assert YV.LABELS[key] in html, key
    # The contract record carries no charges: its net says so, and no charges line shows.
    assert YV.LABELS["net_before"] in html
    assert f">{YV.LABELS['charges']}<" not in html
    assert 'name="robots" content="noindex' in html
    assert f'href="{YV.list_href(year)}"' in html
    body = html[html.index("<main") : html.index("</main>")].lower()
    for share in ("share", "download", "whatsapp", "twitter", "copy link", "todataurl"):
        assert share not in body, share
    assert not re.search(r"<a [^>]*\bdownload\b", html)


def test_the_drawdown_and_rule_adherence_lines_render_from_the_real_code(client, engine):
    """Through the route: the drawdown line always shows, and a rule he set brings the rule
    adherence line, both from the code on main. The months line opens his same-day trades."""
    from datetime import UTC, datetime

    year = _first_year(engine)
    html = client.get(f"/year/{year}").text
    assert YV.LABELS["drawdown"] in html
    assert YV.LABELS["adherence"] not in html  # no rules set yet
    assert f'href="{YV.list_href(year, same_day="yes")}"' in html.replace("&amp;", "&")
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).order_by(m.Trader.id)).first()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="At most 1 trade in a day",
                declared_at=datetime(2000, 1, 1, tzinfo=UTC),
                factor="most_trades",
                value=1,
                applies_from="2000-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
    html = client.get(f"/year/{year}").text
    assert YV.LABELS["adherence"] in html


def test_a_year_he_did_not_trade_in_is_not_found(client):
    assert client.get("/year/1990").status_code == 404
    assert client.get("/year/twenty").status_code == 404


def test_home_links_to_it_in_january_and_not_after(client, engine, monkeypatch):
    year = _first_year(engine)
    monkeypatch.setattr(YV, "today", lambda: date(year + 1, 1, 5))
    html = client.get("/").text
    # TICKET-1364: the link sits at the end of What Scope found, in its signed words
    assert f'<a class="hm-year link" href="/year/{year}">Your {year} in review ›</a>' in html
    monkeypatch.setattr(YV, "today", lambda: date(year + 1, 2, 1))
    assert f'href="/year/{year}"' not in client.get("/").text


def test_scope_home_links_to_his_latest_year(client, engine):
    with make_session(engine) as sess:
        last = int(str(sess.scalar(select(func.max(m.Trip.trading_day))))[:4])
    html = client.get("/mirror").text
    assert YV.INDEX_LINK.format(year=last) in html
    assert f'href="/year/{last}"' in html


def test_the_words_are_the_signed_ones():
    assert SIGNED == ("18640", "18641", "18644", "18645")
    assert YV.MONTHS_LINE == "{made} of the {traded} months you traded"
    assert YV.KEPT_LINE == "Kept your rules on {share} of every 100 trades"
    assert YV.LABELS["net_before"] == "Net before charges"  # comment 18644, signed in 18645


# ---------- review of 19 Dec ----------


def test_a_trade_with_no_time_is_not_counted_in_the_busiest_hour(monkeypatch):
    """A day-level file (Dhan's Global Transactions) gives a trade its day at midnight and no time:
    the year page printed "Busiest hour 00:00". ``metrics.has_times`` (TICKET-1304) leaves a
    trade without times out; with none left there is no busiest hour."""
    monkeypatch.setattr(mx, "has_times", lambda t: t.entry_ts.hour != 0)
    mixed = mx.load_trips(
        [
            row(1, "2026-04-06", "00:00", "1"),
            row(2, "2026-04-06", "00:00", "1"),
            row(3, "2026-04-07", "11:15", "1"),
        ]
    )
    assert YV.build(mixed, 2026).busiest == YV.Hour(11, 1)
    timeless = mx.load_trips([row(1, "2026-04-06", "00:00", "1")])
    assert YV.build(timeless, 2026).busiest is None


def test_one_month_traded_is_said_in_the_singular():
    """The line read "0 of the 1 months you traded"."""
    assert YV.months_line(0, 1) == "0 of the 1 month you traded"
    assert YV.months_line(2, 3) == "2 of the 3 months you traded"


@pytest.mark.parametrize(
    ("nets", "printed"),
    [(("444.60", "-27647"), "−₹27,647"), (("-300.40", "50"), "−₹300")],
    ids=["from-a-peak", "from-the-start"],
)
def test_the_drawdown_prints_the_amount_home_prints_for_the_same_drop(
    client, monkeypatch, nets, printed
):
    """One fall, one amount: each trade in it as printed, added up (TICKET-1458). By hand: after a
    peak of 444.60 the one trade in the fall prints −27,647, and Home's "Biggest drop" says so too.
    The year first printed 27,646, the exact peak and bottom cut once."""
    record = [
        trip(f"t{n}", f"2026-03-0{n + 2}T10:00", f"2026-03-0{n + 2}T10:30", net)
        for n, net in enumerate(nets)
    ]
    real = loader.load_for
    monkeypatch.setattr(loader, "load_for", lambda *a, **kw: (record, real(*a, **kw)[1]))
    year = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", client.get("/year/2026").text))
    home = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", client.get("/").text))
    assert year.split("Max drawdown (peak to trough)")[1].split()[0].rstrip(".") == printed
    assert re.search(r"Biggest drop\D*?([−-]₹[\d,]+)", home).group(1) == printed


# ---------- exact month labels (rikk, 19 Dec; D9 comment 18673, signed in 18674) ----------

MONTH_WORDS_SIGNED = ("18673", "18674")


def _months(*nets: str) -> list:
    """One trade per month, January onward, each with the net given."""
    return mx.load_trips(
        [row(i, f"2026-{i:02d}-05", "10:00", net) for i, net in enumerate(nets, start=1)]
    )


def _pair(review) -> tuple:
    high = (review.high_label, review.high.net) if review.high else None
    low = (review.low_label, review.low.net) if review.low else None
    return high, low


def test_a_year_with_gains_and_losses_says_best_and_worst_month():
    """By hand: +5, -3, +2. Best +5 (January), worst -3 (February)."""
    assert _pair(YV.build(_months("5", "-3", "2"), 2026)) == (
        ("best", Decimal("5")),
        ("worst", Decimal("-3")),
    )


def test_a_year_of_losses_never_says_best_month():
    """By hand: -5, -3, -8. Smallest loss -3, largest loss -8."""
    assert _pair(YV.build(_months("-5", "-3", "-8"), 2026)) == (
        ("smallest_loss", Decimal("-3")),
        ("largest_loss", Decimal("-8")),
    )


def test_a_year_of_gains_says_largest_and_smallest_gain():
    """By hand: +5, +3, +8. Largest gain +8, smallest gain +3."""
    assert _pair(YV.build(_months("5", "3", "8"), 2026)) == (
        ("largest_gain", Decimal("8")),
        ("smallest_gain", Decimal("3")),
    )


def test_a_flat_month_is_neither_a_gain_nor_a_loss():
    """By hand: +5 and 0: one gain only, so "Largest gain" alone. -4 and 0: "Largest loss"
    alone. 0 and 0: no pair."""
    assert _pair(YV.build(_months("5", "0"), 2026)) == (("largest_gain", Decimal("5")), None)
    assert _pair(YV.build(_months("-4", "0"), 2026)) == (None, ("largest_loss", Decimal("-4")))
    assert _pair(YV.build(_months("0", "0"), 2026)) == (None, None)


def test_a_flat_month_beside_gains_and_losses_is_not_the_worst():
    """By hand: +5, 0, -2. Mixed: best +5, worst -2, never the flat month."""
    assert _pair(YV.build(_months("5", "0", "-2"), 2026)) == (
        ("best", Decimal("5")),
        ("worst", Decimal("-2")),
    )


def test_one_month_traded_is_one_line_and_no_pair():
    review = YV.build(_months("-7"), 2026)
    assert review.only == YV.Month("2026-01", Decimal("-7"))
    assert _pair(review) == (None, None)


def test_the_month_labels_are_the_signed_ones():
    assert MONTH_WORDS_SIGNED == ("18673", "18674")
    assert YV.LABELS["best"] == "Best month"
    assert YV.LABELS["worst"] == "Worst month"
    assert YV.LABELS["smallest_loss"] == "Smallest loss"
    assert YV.LABELS["largest_loss"] == "Largest loss"
    assert YV.LABELS["largest_gain"] == "Largest gain"
    assert YV.LABELS["smallest_gain"] == "Smallest gain"
    assert YV.LABELS["only"] == "One month traded"


def test_a_losing_year_page_never_prints_best_month(client, engine, monkeypatch):
    """Through the route: with every month losing, the page says the loss words, not "Best"."""
    year = _first_year(engine)
    real = YV.build

    def all_losing(trips, y, charges=None, rules=None):
        return real(_months("-5", "-3"), 2026, charges=charges, rules=rules)

    monkeypatch.setattr(YV, "build", all_losing)
    html = client.get(f"/year/{year}").text
    assert YV.LABELS["smallest_loss"] in html and YV.LABELS["largest_loss"] in html
    assert YV.LABELS["best"] not in html and YV.LABELS["worst"] not in html
