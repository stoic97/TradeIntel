"""TICKET-1362: the new Home's top row and Account progress.

Gate (from the ticket):
1. Net P&L, the chart's last close and the tag are one figure, the printed sum of every trade.
2. Style pill rule exactly as signed, with its tooltip.
3. Every chip, KPI and "Why? ›" opens the most specific existing page.
4. No new word outside the D9 list signed on the ticket (comment 18926); the words guard passes.
6. The old Start here card, "Continue", the bare "Open your report" link and the big upload card
   are gone from Home.
(Gate 5 is the look: headless Chromium shots in the PR.)

Every record here is made up.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

from services.production.api import formatting
from services.production.api import home_progress as HP
from services.production.api import scope_map as SM
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
START = datetime(2026, 3, 2, 10, 0, tzinfo=IST)


def trip(n, net, day=0, minutes=10, held_days=0, hour=10, lots=1) -> mx.Trip:
    opened = START.replace(hour=hour) + timedelta(days=day, minutes=n)
    closed = opened + timedelta(days=held_days, minutes=minutes)
    line = mx.TradeLine("NIFTY", "OPT", "Buy", 75, D(100), D(100), D(net), entry_ts=opened)
    return mx.Trip(
        trip_id=f"t{day}-{n}",
        symbol="NIFTY",
        trading_day=opened.date().isoformat(),
        entry_ts=opened,
        exit_ts=closed,
        holding_seconds=int((closed - opened).total_seconds()),
        net=D(net),
        lots=lots,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(line,),
    )


class Imp:
    fees_available = False
    export_date = None


def text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ---------- 1. one figure: Net P&L, the chart's last close and its tag ----------

# Worked by hand before the run. Net P&L is the record's result added up exact and rounded once,
# half away from zero, the figure Scope's dial and After charges print (mx.period_result):
#   100.60 + 50.60 - 30.70 = 120.50 -> half way, away from zero: printed +121.
# Each trade rounded on its own along its day would add up to 120 instead: day one runs 100.60
# -> 101, then 151.20 -> 151, so 101 and 50; day two -30.70 -> -31; 101 + 50 - 31 = 120.
PAISE = [trip(0, "100.60"), trip(31, "50.60"), trip(0, "-30.70", day=1)]


def test_net_kpi_is_the_record_cut_once():
    k = HP.kpis(PAISE)
    assert k["net"] == D("120.50")
    assert formatting.rupees(k["net"]) == "+₹121"
    assert k["net_href"] == "/mirror/fact/risk/trades"


def test_the_charts_last_close_and_its_tag_are_the_net_kpi():
    view = HP.candles(PAISE, Imp(), None, "d", calculated=False)
    assert view["enough"]
    assert formatting.rupees(view["run"].candles["day"][-1].close) == "+₹121"
    svg = str(view["chart"])
    assert formatting.rupees(D(121)) in text(svg)  # the last value's tag
    assert str(view["chart_wide"]).count("hy-candle ") == 2  # one candle a day, no volume bars
    assert "hy-vol" not in svg


# ---------- 2. the style pill ----------

SCALPER = [trip(i, 10, day=i, minutes=5) for i in range(5)]  # median hold 5 min
INTRADAY = [trip(i, 10, day=i, minutes=40) for i in range(5)]  # 40 min, closed the same day
POSITIONAL = [trip(i, 10, day=i * 3, held_days=1) for i in range(3)] + [
    trip(9, 10, day=20, minutes=5)
]  # 3 of 4 held past the day


def test_style_follows_the_signed_rule():
    assert HP.style(SCALPER) == ("Scalper", "From your median hold: under 15 minutes")
    assert HP.style(INTRADAY) == (
        "Intraday",
        "From your median hold: 15 minutes or more, closed the same day",
    )
    assert HP.style(POSITIONAL) == ("Positional", "From your trades: most were held past the day")


def test_fifteen_minutes_is_intraday_not_scalper():
    at_15 = [trip(i, 10, day=i, minutes=15) for i in range(3)]
    assert HP.style(at_15)[0] == "Intraday"


def test_half_held_is_not_positional():
    half = [trip(0, 10, held_days=1), trip(1, 10, day=1, minutes=5)]
    assert HP.style(half)[0] == "Scalper"


# ---------- 3. every chip, KPI and Why opens the most specific page ----------


def test_id_chips_open_their_pages():
    tid = HP.trader_id(SCALPER)
    by_label = {c["label"]: c for c in tid["chips"]}
    assert list(by_label) == [
        "main book",
        "usual size",
        "median hold",
        "trades a day",
        "busiest hour",
    ]
    # a named book opens its trades; "Other options" pools several, so it opens no one list
    book = by_label["main book"]["value"]
    assert by_label["main book"]["href"] == (
        None if book == mx.OTHER_OPTIONS else SM.see_all_href("risk", book=book)
    )
    assert by_label["median hold"]["href"] == "/mirror/fact/held"
    assert by_label["busiest hour"]["href"] == "/scope/hero/clock"
    assert by_label["busiest hour"]["value"] == "10:00–11:00"
    assert by_label["usual size"]["value"] == "1 lot"


def test_kpis_open_their_pages():
    held = [*SCALPER, trip(0, 10, day=30, held_days=2)]
    k = HP.kpis(held)
    assert k["rate_href"] == "/mirror/fact/risk/trades?result=winners&same_day=yes"
    assert k["ratio_href"] == "/mirror/fact/math"
    assert k["same_day_basis"] is True


class Side:
    def __init__(self, label, net):
        self.label, self.net = label, D(net)


def test_edge_puts_the_side_that_made_more_first_and_opens_its_hero():
    card = {
        "sides": [Side("3 or more trades", -900), Side("1–2 trades", 400)],
        "href": "/scope/hero/behaviour",
    }
    e = HP.finding(card)
    assert [s["label"] for s in e["sides"]] == ["1–2 trades a day", "3 or more trades"]
    assert e["href"] == "/scope/hero/behaviour"
    assert HP.finding(None) is None and HP.finding({"sides": None}) is None


# Ruled on 1364 (comment 18928): the chip shows only when its better side made money. Worked by
# hand: +400 and -900 -> shown, +400 first; -100 and -900 -> hidden (the better side lost);
# +0.40 and -50 -> hidden (the better side prints ₹0: .40 is under half); +1 and -50 -> shown
# (prints +₹1).
def test_edge_shows_only_when_its_better_side_made_money():
    def edge(a, b):
        return HP.finding(
            {"sides": [Side("3 or more trades", a), Side("1–2 trades", b)], "href": "/h"}
        )

    assert edge(-900, 400) is not None
    assert edge(-900, -100) is None
    assert edge(-50, "0.40") is None
    assert edge("-50", 1) is not None


def test_home_has_no_edge_chip_when_both_sides_lost():
    from services.production.api.app import TEMPLATES

    card = {"sides": [Side("3 or more trades", -900), Side("1–2 trades", -100)], "href": "/h"}
    html = TEMPLATES.env.get_template("home/_account_progress.html").render(
        how={"anchor": "how", "enough": False},
        tid=None,
        kpis={"net": D(-1000), "strike": None, "ratio": None, "even": None},
        finding=HP.finding(card),
    )
    assert "hs-find" not in html and "Your edge" not in html


def test_win_loss_ratio_is_average_win_over_average_loss():
    assert HP.ratio(D(900), D(600)) == D("1.5")
    assert HP.ratio(None, D(1)) is None


# ---------- through the route: the page as he reads it ----------


def test_home_reads_as_the_new_top(client):
    html = client.get("/").text
    main = html[html.index("<main") :]
    words = text(main)
    for line in (
        "Open Scope",
        "Upload new trades",
        "Guide me",
        "Account progress",
        "Net P&L",
        "Batting average",
        "Win/loss ratio",
        "main book",
        "median hold",
        "trades a day",
        "busiest hour",
    ):
        assert line in words, line
    assert 'aria-label="Your account: Fixture"' in main
    assert re.search(r'<a class="btn btn--primary hs-btn" href="/mirror">Open Scope</a>', main)
    assert re.search(
        r'<a class="btn btn--secondary hs-btn" href="/connect">Upload new trades', main
    )
    # the chart: no volume bars, no O/H/L/C text block; each candle opens its day
    assert "hy-vol" not in main and "hy-readout__ohlc" not in main
    assert re.search(r'<a href="/mirror/day/\d{4}-\d\d-\d\d" class="hy-candle', main)


def test_the_old_top_of_home_is_gone(client):
    main = client.get("/").text
    main = main[main.index("<main") :]
    words = text(main)
    assert "start-here" not in main  # the Start here card
    assert "home__continue" not in main and "Continue" not in words
    assert "Open your report" not in words
    assert "upload-card" not in main
    assert "How you got here" not in words


def test_nothing_from_the_preview_reaches_home(client):
    """The prototype's preview words and parameters stay out of the real Home."""
    main = client.get("/?state=ask&focus=1&seen=1&bg=a").text
    assert "/home-preview" not in main
    assert "Since your last upload" not in text(main)
    assert "hs-ap--a" not in main


def test_the_net_kpi_and_the_charts_tag_agree_on_the_page(client):
    """The tag prints the chart's own short form of the same figure (charts.short)."""
    from services.production.api import charts

    main = client.get("/").text
    kpi = unescape(re.search(r'hs-kpi__fig num num--\w+">([^<]+)<', main).group(1)).strip()
    value = D(re.sub(r"[^\d]", "", kpi)) * (-1 if kpi.startswith("−") else 1)
    last = [
        unescape(x).strip() for x in re.findall(r'class="hy-last-text[^"]*"[^>]*>([^<]+)<', main)
    ]
    assert len(last) == 2 and set(last) == {charts.short(value)}, (kpi, last)


# ---------- 4. the words: only the signed ones ----------

# D9 signed on this ticket, comment 18926 ("Top row and Account progress"), typed from it.
SIGNED = {
    "Open Scope",
    "Upload new trades",
    "Guide me",
    "Account progress",
    "Scalper",
    "Intraday",
    "Positional",
    "From your median hold: under 15 minutes",
    "From your median hold: 15 minutes or more, closed the same day",
    "From your trades: most were held past the day",
    "main book",
    "usual size",
    "median hold",
    "trades a day",
    "busiest hour",
    "your style",  # the style's own label where the file has no times (1464, comment 19336)
    "Net P&L",
    "Batting average",
    "needed",
    "Win/loss ratio",
    "avg win",
    "avg loss",
    "Average win · average loss",
    "Your edge",
    "Why? ›",
    # words on main before this ticket, kept as they were
    "Not enough trades yet.",
    "Before charges: your file has no charges column",
    "Same-day trades: positions held past the day are left out",
    "a day",
}


def test_the_new_templates_say_only_signed_words():
    from pathlib import Path

    root = Path("services/production/api/templates/home")
    said = []
    for name in ("_top_row.html", "_account_progress.html"):
        src = (root / name).read_text(encoding="utf-8")
        src = re.sub(r"\{#.*?#\}", " ", src, flags=re.S)
        src = re.sub(r"\{%.*?%\}|\{\{.*?\}\}", "\n", src, flags=re.S)
        src = re.sub(r"<svg\b.*?</svg>", "\n", src, flags=re.S)
        for attr in re.findall(r'(?:title|aria-label)="([^"{}]+)"', src):
            if attr.strip():
                said.append(attr.strip())
        for chunk in re.split(r"<[^>]+>|\n", src):
            chunk = unescape(chunk).strip(" ·:\n")
            if chunk and re.search(r"[A-Za-z]", chunk):
                said.append(chunk)
    allowed = SIGNED | {"Book", "Timeframe", "Your account:"}
    unsigned = [w for w in said if w not in allowed]
    assert unsigned == [], unsigned
