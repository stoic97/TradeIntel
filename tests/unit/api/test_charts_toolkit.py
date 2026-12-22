"""TICKET-992: one chart toolkit every Scope chart draws with.

Six charts are coming, and the home card (987) already wrote its own axis label, ticks and
axis drawing. If each chart copies that they drift: one writes -₹47,500 as "-₹48k", another
doesn't. So the pieces live in one module of pure functions, and the card draws through it
and renders byte for byte as it did. All values here are made up.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import re
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from markupsafe import Markup

from services.production.api.app import create_app
from services.production.api.figures import Figure
from tests.helpers.form_token import token_for
from tests.helpers.upload import sign_up

D = Decimal
MINUS = "\u2212"
ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "services" / "production" / "api" / "charts.py"
APP_CSS = ROOT / "services" / "production" / "api" / "static" / "css" / "app.css"


def charts():
    assert importlib.util.find_spec("services.production.api.charts"), (
        "no services/production/api/charts.py"
    )
    return importlib.import_module("services.production.api.charts")


# ---------- 1. one module of pure functions ----------


def test_the_toolkit_is_one_module_with_nothing_but_drawing_in_it():
    c = charts()
    for name in ("short", "ticks", "axis", "time_labels", "cell_tone", "hatch", "text_table"):
        assert callable(getattr(c, name, None)), name
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    for banned in (
        "fastapi",
        "starlette",
        "sqlalchemy",
        "jinja2",
        "services.production.db",
        "services.production.api.templating",
    ):
        assert not any(m == banned or m.startswith(banned + ".") for m in imported), banned


# ---------- short: the axis label ----------


@pytest.mark.parametrize(
    "value, said",
    [
        ("0", "₹0"),
        ("999", "₹999"),
        ("-999", f"{MINUS}₹999"),
        ("1000", "₹1k"),
        ("-1000", f"{MINUS}₹1k"),
        ("47500", "₹47.5k"),
        ("-47500", f"{MINUS}₹47.5k"),
        ("100000", "₹1L"),
        ("-100000", f"{MINUS}₹1L"),
        ("103439", "₹1.0L"),
        ("-103439", f"{MINUS}₹1.0L"),
        ("120000", "₹1.2L"),
    ],
)
def test_short_writes_an_axis_label_as_a_trader_reads_one(value, said):
    assert charts().short(D(value)) == said


def test_a_half_thousand_is_never_rounded_up_to_the_next_thousand():
    assert charts().short(D("-47500")) != f"{MINUS}₹48k"


# ---------- ticks ----------


def _steps_ok(lo, hi, tick):
    mantissa = tick / D(10) ** tick.adjusted()
    assert mantissa in (D(1), D(2), D("2.5"), D(5)), tick
    assert lo % tick == 0 and hi % tick == 0
    assert 3 <= (hi - lo) / tick <= 7


def test_ticks_on_a_range_holding_zero():
    lo, hi, tick = charts().ticks(D("-4300"), D("12100"))
    _steps_ok(lo, hi, tick)
    assert lo <= D("-4300") and hi >= D("12100") and lo < 0 < hi


def test_ticks_on_an_all_negative_range():
    lo, hi, tick = charts().ticks(D("-23950"), D("-2100"))
    _steps_ok(lo, hi, tick)
    assert lo <= D("-23950") and D("-2100") <= hi <= 0


def test_ticks_on_a_tiny_range_never_step_below_a_rupee():
    lo, hi, tick = charts().ticks(D("10"), D("12"))
    assert tick == 1 and lo <= 10 and hi >= 12
    lo, hi, tick = charts().ticks(D("5"), D("5"))
    assert tick >= 1 and lo <= 5 <= hi


# ---------- axis ----------


def _y(lo, hi):
    return lambda v: 12 + float((hi - v) / (hi - lo)) * 200


def test_axis_draws_grid_zero_reference_and_the_last_tag_by_sign():
    c = charts()
    lo, hi, tick = D("-10000"), D("20000"), D("5000")
    back, front = c.axis(
        lo,
        hi,
        tick,
        _y(lo, hi),
        left=6,
        right=58,
        width=358,
        ref=(D("15000"), "Your high ₹15,000"),
        last=D("-2000"),
    )
    assert isinstance(back, Markup) and isinstance(front, Markup)
    assert back.count('class="ch-grid"') == 7
    assert back.count('class="ch-axis"') == 7 and ">₹20k<" in back and f">{MINUS}₹10k<" in back
    assert back.count('class="ch-zero"') == 1
    assert 'class="ch-ref"' in back and "Your high ₹15,000" in back
    assert 'class="ch-last ch-last--loss"' in front and f">{MINUS}₹2k<" in front
    back2, front2 = c.axis(
        D(5000), D(20000), tick, _y(D(5000), D(20000)), left=6, right=58, width=358, last=D(12000)
    )
    assert "ch-zero" not in back2 and "ch-ref" not in back2 and "ch-last--gain" in front2


# ---------- time_labels ----------


def _texts(labels):
    return [lab.text for lab in labels]


def _gaps_ok(labels, gap=28):
    xs = [lab.x for lab in labels]
    assert all(b - a >= gap for a, b in pairwise(xs)), xs


def test_month_labels_on_102_weeks_skip_collisions_and_january_shows_its_year():
    from datetime import date, timedelta

    c = charts()
    start = date(2024, 9, 2)
    step = (358 - 6 - 58) / 102
    points = [(6 + step * (i + 0.5), (start + timedelta(weeks=i)).isoformat()) for i in range(102)]
    labels = c.time_labels(points, kind="month", y=294)
    _gaps_ok(labels)
    assert len(labels) < 24  # 23 months would collide at this width
    assert "Jan" not in _texts(labels)  # a January that fits is written as its year
    for lab in labels:
        assert (
            lab.text == points[lab.index][1][:4]
            if points[lab.index][1][5:7] == "01"
            else lab.text != "2025"
        )


def test_january_shows_its_year_when_it_fits():
    from datetime import date

    c = charts()
    months = [date(2025, m, 1).isoformat() for m in range(9, 13)] + [
        date(2026, m, 1).isoformat() for m in range(1, 5)
    ]
    labels = c.time_labels([(6 + 36 * i, m) for i, m in enumerate(months)], kind="month", y=294)
    assert _texts(labels) == ["Sep", "Oct", "Nov", "Dec", "2026", "Feb", "Mar", "Apr"]
    years = c.time_labels([(6 + 36 * i, m[:7]) for i, m in enumerate(months)], kind="year", y=294)
    assert _texts(years) == ["2025", "2026"]


def test_minute_of_day_labels_for_a_trading_session():
    c = charts()
    minutes = list(range(9 * 60 + 15, 15 * 60 + 31, 15))  # 09:15 to 15:30
    step = (358 - 6 - 58) / len(minutes)
    labels = c.time_labels(
        [(6 + step * (i + 0.5), m) for i, m in enumerate(minutes)], kind="minute", y=294
    )
    _gaps_ok(labels)
    assert _texts(labels)[0] == "09:15"
    assert all(re.fullmatch(r"\d\d:\d\d", t) for t in _texts(labels))


def test_minute_offsets_after_an_entry():
    c = charts()
    offsets = list(range(0, 31, 5))
    step = (358 - 6 - 58) / len(offsets)
    labels = c.time_labels(
        [(6 + step * (i + 0.5), m) for i, m in enumerate(offsets)], kind="offset", y=294
    )
    assert _texts(labels) == ["0", "5", "10", "15", "20", "25", "30"]


# ---------- cell_tone, and colour in one place ----------


def test_cell_tone_colours_rupees_by_sign_in_four_steps():
    c = charts()
    scale = D(4000)
    assert c.cell_tone(D(1000), scale) == "ch-cell ch-cell--gain-1"
    assert c.cell_tone(D(2000), scale) == "ch-cell ch-cell--gain-2"
    assert c.cell_tone(D(3000), scale) == "ch-cell ch-cell--gain-3"
    assert c.cell_tone(D(4000), scale) == "ch-cell ch-cell--gain-4"
    assert c.cell_tone(D(9000), scale) == "ch-cell ch-cell--gain-4"
    assert c.cell_tone(D(-1), scale) == "ch-cell ch-cell--loss-1"
    assert c.cell_tone(D(-3500), scale) == "ch-cell ch-cell--loss-4"
    assert c.cell_tone(Figure(D(-2000), "rupees"), scale) == "ch-cell ch-cell--loss-2"


def test_a_zero_or_empty_cell_is_the_surface():
    c = charts()
    for value in (D(0), None, Figure(D(0), "rupees")):
        assert c.cell_tone(value, D(4000)) == "ch-cell ch-cell--surface"


def test_counts_and_rates_are_never_coloured():
    c = charts()
    for value in (
        12,
        Figure(12, "trades"),
        Figure(43, "percent"),
        0.43,
        Figure(D("0.43"), "of 100"),
    ):
        assert c.cell_tone(value, D(4000)) == "ch-cell ch-cell--ink", value


# ---------- hatch ----------


def test_hatch_is_the_clock_s_own_pattern():
    out = charts().hatch(10, 20, 30, 40)
    assert out == Markup(
        '<rect x="10.0" y="20.0" width="30.0" height="40.0" class="chart__hatch"/>'
    )


# ---------- text_table ----------


def test_text_table_writes_every_figure_through_figure():
    c = charts()
    html = c.text_table(
        [["Mon", Figure(D(-1500), "rupees"), Figure(7, "trades")]],
        ["Day", "Result", "Trades"],
        caption="Every day as numbers",
    )
    assert html.startswith('<table class="table ch-table">')
    assert "<caption>Every day as numbers</caption>" in html
    assert "<th>Day</th>" in html and f"{MINUS}₹1,500" in html and ">7<" in html
    with pytest.raises(TypeError):
        c.text_table([["Mon", D(-1500)]], ["Day", "Result"])


# ---------- 5. no script, no new CSS file ----------


def test_every_class_the_toolkit_draws_is_styled_in_one_app_css_block():
    css = APP_CSS.read_text(encoding="utf-8")
    assert css.count("/* charts toolkit */") == 1
    block = css.split("/* charts toolkit */", 1)[1].split("\n/*", 1)[0]
    c = charts()
    lo, hi = D(-10000), D(20000)
    drawn_markup = "".join(
        [
            *c.axis(
                lo,
                hi,
                D(5000),
                _y(lo, hi),
                left=6,
                right=58,
                width=358,
                ref=(D(5000), "a line"),
                last=D(-1),
            ),
            *c.axis(lo, hi, D(5000), _y(lo, hi), left=6, right=58, width=358, last=D(1)),
            *c.axis(lo, hi, D(5000), _y(lo, hi), left=6, right=58, width=358, last=D(0)),
            *(lab.svg for lab in c.time_labels([(10, 0), (60, 5)], kind="offset", y=294)),
            c.text_table([["a", Figure(1, "trades")]], ["x", "y"]),
        ]
    )
    drawn = set(re.findall(r"\bch-[a-z0-9-]+", drawn_markup))
    for value in (None, D(0), 3, D(1), D(-1), D(2), D(-2), D(3), D(-3), D(4), D(-4)):
        drawn |= set(c.cell_tone(value, D(4)).split())
    assert len(drawn) > 15, drawn
    for cls in drawn:
        assert f".{cls}" in block, cls
    assert "<script" not in MODULE.read_text(encoding="utf-8")
    css_files = sorted(p.name for p in APP_CSS.parent.glob("*.css"))
    assert css_files == ["app.css", "components.css", "fonts.css", "motion.css", "tokens.css"], (
        css_files
    )


# ---------- 2. the home card draws through it, byte for byte ----------

# sha256 of the card's HTML for every book and timeframe on the demo file, taken on 987's
# branch before the card used the toolkit, then re-taken on main when 1025 changed one column:
# each row's "In the <period>" figure became the difference of the closes as written, so the
# column adds up to its own "Ended at". That column is left out of the digest (its own test is
# test_figures_agree); everything else on the card is still pinned byte for byte, and these
# digests are main's own with the column left out. Moved once more, on purpose, by 1027 (month
# names on the month view, the axis label under the last tag dropped, the count label ending
# inside the chart), re-taken on main merged with 1027. The demo file is synthetic.
# Re-taken again for 1026 on main merged in: the card says "same-day trades" beside needed and
# names the demo's one held position in its Result note. Re-taken once more for the review of 24 Nov
# 21:19: with a position held, the card's whole-record figure is labelled "Whole record", not "Result".
# Moved again by 1080 (24 Nov 22:23 ruling): the card lands on the latest period that is not almost
# nothing, and its readout names the thin period it passes instead of calling the one shown usual;
# only all/w and the default view (the same card) moved.
# Re-taken for TICKET-1201: a book "Your books" gives its own row now has a chip (the demo's
# Stocks and ETFs), and a book's chip names it on the result tile. The demo's rate is unchanged: it
# has more than 30 decided trades.
# Re-taken for TICKET-1321: the day table says which months it covers. Only the three day views
# move, and each hashes to its old digest with that one paragraph taken out.
BEFORE = {
    "all/d": "28df986fd690027bb47e7eb68de81b12839bee06776f0fa3b1dbf477c230a194",
    "all/w": "1ef99371e25fc3c68bafd99b31c0309f533945a0f5f5336a20135307346965ce",
    "all/m": "769e138e2e629b9d29863be57440e118f8365517a4fbf0aa20a94be342cb1f84",
    "crude-options/d": "982c9c2b134024d9e9f452562d49cfc586d6031c3826e47563aafb9cd91cd467",
    "crude-options/w": "aaab7dd6726bc57a59b2b81a1584c4bd48ba77f91867b12ff2930d6bb01104f4",
    "crude-options/m": "26113a3a4119da6a45bec2a52968a4dfbaac9f336a64bd8482185710c411a830",
    "nifty-options/d": "d4429c293c35de96fcd0b5665ecc32b5a185c7397b010bb08fea2a463f17cbd6",
    "nifty-options/w": "682a3d5d7a418a281a65baa435238c8a6422633ff74fa5eda5c1d478b2344e8b",
    "nifty-options/m": "a9610fa670b43d41b6e7fba1ec26e2934c1f4d15100c39cfed8cebce175f3815",
    "default": "1ef99371e25fc3c68bafd99b31c0309f533945a0f5f5336a20135307346965ce",
}
# Re-taken for TICKET-1138: the held-past-the-day note now keeps only its amount unbreakable
# ("2 positions, <span class=\"hy-nowrap\">+₹N</span>"), so the phrase can wrap on a phone. The
# card's HTML differs from before by that one span and nothing else (diffed on the demo).
# Re-taken for TICKET-1141: the candle caption names its unit ("showing your last 60 of 63 days").
# Only all/d moves (the demo's one view cut at 60); with " days" taken out it hashes to the old
# digest exactly.


def _card(html):
    card = re.search(r'<section[^>]*id="how".*?</section>', html, re.DOTALL).group(0)
    return re.sub(r'(<tr class="hy-row">(?:<td.*?</td>){2})<td.*?</td>', r"\1", card)


def test_the_home_card_draws_through_the_toolkit():
    src = (ROOT / "services" / "production" / "api" / "how_you_got_here.py").read_text(
        encoding="utf-8"
    )
    assert "from services.production.api import charts" in src or "import charts" in src
    assert "def short(" not in src and "def _ticks(" not in src


def test_the_home_card_renders_byte_for_byte_as_before(engine):
    """TICKET-1362: Home's chart is now Account progress, so the How card is no longer on "/";
    its template still draws from this module, and these digests pin it, rendered from the demo
    record exactly as "/" drew it (the same build, the same charges flag)."""
    from services.production.api import how_you_got_here as H
    from services.production.api.app import TEMPLATES
    from services.production.charges import record as charge_record
    from services.production.db import models as m
    from services.production.db.session import make_session
    from services.production.mirror import loader

    client = sign_up(TestClient(create_app()), engine, "D-1", "visitor")
    token = token_for(client)
    client.post("/upload/demo", data={"csrf_token": token})
    with make_session(engine) as sess:
        trader = sess.query(m.Trader).filter_by(login_id="visitor").one()
        trips, imp = loader.load_for(sess, trader)
        calculated = charge_record.known(sess, imp)

    def drawn(book=None, tf=None) -> str:
        view = H.build(trips, imp, book, tf, calculated=calculated)
        html = TEMPLATES.env.get_template("_how_you_got_here.html").render(how=view)
        return hashlib.sha256(_card(html).encode()).hexdigest()

    now = {"default": drawn()}
    for key in BEFORE:
        if key == "default":
            continue
        book, tf = key.split("/")
        now[key] = drawn(book, tf)
    assert now == BEFORE
