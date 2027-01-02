"""TICKET-1505: Home names the peak of his running result once, as the money page's drawdown does.

Home's chart drew "Your high" from his exact running result after charges, rounded once. The
Biggest drop tile said "from +₹…" from a second walk: each trade at its printed figure (a step of
its own day's running result, rounded on that day), added up. A day's rounding is lost each day,
so over a few days with paise the two labels of one peak landed rupees apart. The tile now reads
the money page's own drawdown (``metrics.fall_from_peak``): its peak, rounded once as every rupee
figure is, and its fall, the trades in it at their printed figures added up.

Every trade is made up, one trade a day, and worked by hand before the run. A trade prints as the
step of its day's running result, and with one trade a day that is the trade itself, rounded:

    a 02 Mar  +300.70   runs   300.70
    b 03 Mar  +300.70   runs   601.40
    c 04 Mar  +399.00   runs 1,000.40   the peak, with paise
    d 05 Mar  -200.00   runs   800.40
    e 06 Mar  -300.00   runs   500.40   the bottom
    f 09 Mar   +50.00   runs   550.40

    The peak, exact 1,000.40, rounded once: +₹1,000 (cut toward zero, or half away from zero).
    The trades to it at their printed figures, added up: 300 + 300 + 399 = 999 when each day is
    cut toward zero, 301 + 301 + 399 = 1,001 when each is rounded half away from zero. Neither is
    the peak.
    The fall is d and e: 200 + 300 = 500, from 04 Mar to 06 Mar. The peak less the bottom, each
    rounded once: 1,000 - 500 (500.40) = 500, the same.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

from tests.helpers.drawn_record import drawn_from, trip

RECORD = [
    trip("a", "2026-03-02T10:00", "2026-03-02T10:30", "300.70"),
    trip("b", "2026-03-03T10:00", "2026-03-03T10:30", "300.70"),
    trip("c", "2026-03-04T10:00", "2026-03-04T10:30", "399.00"),
    trip("d", "2026-03-05T10:00", "2026-03-05T10:30", "-200.00"),
    trip("e", "2026-03-06T10:00", "2026-03-06T10:30", "-300.00"),
    trip("f", "2026-03-09T10:00", "2026-03-09T10:30", "50.00"),
]
PEAK = Decimal(1000)  # 1,000.40 rounded once
FALL = Decimal(500)  # d and e at their printed figures: 200 + 300

# A new high after the fall: g takes him from 550.40 to 1,150.40, his high, rounded once +₹1,150.
# The fall he had is the same fall, from the same peak: the tile's "from" is the peak that fall
# started at (+₹1,000), and the chart's "Your high" is the higher one he made since (+₹1,150).
LATER_HIGH = [*RECORD, trip("g", "2026-03-10T10:00", "2026-03-10T10:30", "600.00")]

MONEY_PAGE = "/mirror/fact/money"
LIST = "/mirror/fact/risk/trades?fall=deepest"
FIGURE = r"([+−-]?)₹([\d,]+)"


def plain(markup: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def rupee(sign: str, digits: str) -> Decimal:
    return Decimal(digits.replace(",", "")) * (-1 if sign in ("−", "-") else 1)


def chart_highs(page: str) -> list[Decimal]:
    """Every "Your high" the Home chart draws (a phone's chart and a desktop's)."""
    return [rupee(*m) for m in re.findall(r"Your high\s*" + FIGURE, page)]


def tile(page: str) -> tuple[Decimal, Decimal, str]:
    """The Biggest drop tile: its figure, the peak after "from", and the words under it."""
    m = re.search(r"Biggest drop\s*" + FIGURE + r"\s*(from\s*" + FIGURE + r")", page)
    assert m, page[:800]
    return rupee(m.group(1), m.group(2)), rupee(m.group(4), m.group(5)), m.group(3)


def home(client, monkeypatch, record) -> str:
    got = drawn_from(client, monkeypatch, record).get("/")
    assert got.status_code == 200
    return plain(got.text)


# ---------- gates 1 and 2: one peak, one figure, to the rupee ----------


def test_the_chart_and_the_tile_print_the_peak_as_one_figure(client, monkeypatch):
    page = home(client, monkeypatch, RECORD)
    highs = chart_highs(page)
    assert highs and set(highs) == {PEAK}, highs
    _drop, peak, _words = tile(page)
    assert peak == PEAK


def test_the_tile_never_prints_the_peak_added_up_from_the_days(client, monkeypatch):
    """The negative space: neither day-by-day sum of the trades to the peak is on Home."""
    page = home(client, monkeypatch, RECORD)
    assert "₹999" not in page
    assert "₹1,001" not in page


def test_the_tiles_peak_is_the_peak_its_fall_started_at(client, monkeypatch):
    """A later, higher high moves the chart's "Your high", never the fall's own peak."""
    page = home(client, monkeypatch, LATER_HIGH)
    assert set(chart_highs(page)) == {Decimal(1150)}
    drop, peak, _words = tile(page)
    assert (drop, peak) == (-FALL, PEAK)


# ---------- gate 3: the money page's drawdown and its list are unchanged ----------


def test_the_tiles_fall_is_the_money_pages_and_its_lists(client, monkeypatch):
    reader = drawn_from(client, monkeypatch, RECORD)
    money, listed = plain(reader.get(MONEY_PAGE).text), plain(reader.get(LIST).text)
    line = r"₹([\d,]+)\s*, from 04 Mar 2026 to 06 Mar 2026"
    for page in (money, listed):
        m = re.search(line, page)
        assert m and Decimal(m.group(1).replace(",", "")) == FALL, page[:800]
    drop, _peak, _words = tile(plain(reader.get("/").text))
    assert drop == -FALL


# ---------- gate 4: no new words ----------


def test_the_tile_says_only_from_and_the_figure(client, monkeypatch):
    page = home(client, monkeypatch, RECORD)
    _drop, _peak, words = tile(page)
    assert re.fullmatch(r"from\s*\+₹1,000", words), words
    assert "before charges" not in page.split("Biggest drop", 1)[1][:200].lower()
