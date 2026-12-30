"""Scope's first page tells one story: the result, where the money went, one hook, the books, and
the rest of the dial (rikk's review of the local prototype, 26 Dec 2026).

Gate lines 1-4 are pinned here; line 5 is a person's read on staging. Rulings of 26 Dec: (1) the
page sums to the result, and every trade list a figure opens ends with a Total line equal to
that figure; (2) Scope owns the money story, and Home links to it.

Every figure below was worked by hand before the run. A rupee figure is rounded once, half away
from zero.

[A] The charged record: three made-up WIDGETOIL option round trips (100 bought at 52.00, sold at
    57.00: gross +500 each), on 30 Sep, 1 Oct and 2 Oct 2024. The two from 1 Oct are priced at
    55.595178 each (worked by hand in tests/unit/charges/test_charges_switched_on.py):

      before them  3 x 500                       = 1,500.00, printed +₹1,500
      charges      2 x 55.595178                 = 111.190356
      the result   1,500 - 111.190356            = 1,388.809644, printed +₹1,389 (.81, up)
      the charges as the charges page prints them, before less after, each rounded once:
                   1,500 - 1,389                 = ₹111
      the result is a gain, so no "of every 100 rupees you lost".

    Home's tile: "Charges took ₹111 of your +₹1,389 result ›".

[B] Paise, held past the day and closed the same day (no charges):

      held past the day    3 x +100.40   exact +301.20, rounded alone +301
      closed the same day  4 x  -50.45   exact -201.80, rounded alone -202 (away from zero)
      the result                         exact  +99.40, printed  +99
      +301 - 202 = +99, the result, so no part moves.

      held 3 x +0.20 (+0.60, rounded alone +1), same day 2 x -0.15 (-0.30, rounded alone 0):
      the result +0.30 prints 0, a rupee under +1 + 0, so the part whose rounding moved it
      furthest up gives the rupee back: the held part (up 0.40; the same-day part down 0.30),
      to 0. 0 + 0 = 0.

      With 1.30 charged on each of the seven trades (each trade's own figure is after them):
      before them +99.40 + 9.10 = +108.50, printed +109 (.50, away from zero); the result
      +99.40, printed +99; the charges as the charges page prints them, before less after:
      109 - 99 = 10 (rounded alone, 9.10 would print 9 and split the card from the page).

      The list of every trade totals the result as printed, +99, not the sum of its trades each
      rounded on its own day (3 x +100 + 4 x -50 = +100).

[C] Two books in paise, each trade on its own day:

      Crude options  20 x -0.33   exact -6.60, rounded alone -7 (away from zero)
      NIFTY options  20 x -0.33   exact -6.60, rounded alone -7
      the result                  exact -13.20, printed -13; -7 - 7 = -14 is a rupee over, so
      the earlier book on a tie gives it back: Crude options -6, NIFTY options -7.
      Crude's list totals -6 (its row), not its own rounding of -7.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest

from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from services.production.charges import waterfall
from tests.helpers import worlds
from tests.helpers.openers import split
from tests.helpers.scope_chapters import IMP
from tests.helpers.scope_home_verdict import t
from tests.helpers.upload import upload, upload_client
from tests.unit.api.templating import template_env

API = Path("services/production/api")
STORY_CSS = API / "static" / "css" / "pages" / "scope-home-story.css"

# ---------- reading a page ----------


def words(html: str) -> str:
    html = re.sub(r"<(script|style|svg)[^>]*>.*?</\1>", " ", html, flags=re.S)
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())
    return re.sub(r" ([.,;:])", r"\1", text)


def content(html: str) -> str:
    """The page under the dial: the story column, from the filter bar to the foot."""
    return html.split('<main class="screen__body', 1)[1]


def section(html: str, marker: str) -> str:
    start = html.index(marker)
    end = html.find("</section>", start)
    return html[start:end]


FIGURE = re.compile(
    r'<a class="figure-link" href="([^"]+)" aria-label="([^"]+) rupees: open the trades behind it">'
    r"([^<]+)</a>(\s*</span>)?\s*([^<]{0,8})"
)
TOTAL = re.compile(r'<p class="trade-total">.*?<span class="num[^"]*">([^<]+)</span></p>', re.S)

CHARGED_FILE_HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)


def _round_trip(day: str) -> list[str]:
    contract = "WIDGETOIL 17 OCT 6950 CALL"
    return [
        f"{day},10:00:00,{contract},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
        f"{day},10:30:00,{contract},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    ]


CHARGED_FILE = (
    "\n".join(
        [
            CHARGED_FILE_HEADER,
            *(r for d in ("2024-09-30", "2024-10-01", "2024-10-02") for r in _round_trip(d)),
        ]
    )
    + "\n"
).encode()


@pytest.fixture()
def pages(engine) -> dict[str, tuple[object, str]]:
    """Scope home as the demo trader reads it, and the sample signed out: (client, html)."""
    demo = worlds.client_from(worlds.demo(), engine)
    assert demo is not None
    out = worlds.signed_out()
    return {"/mirror": (demo, demo.get("/mirror").text), "/sample": (out, out.get("/sample").text)}


@pytest.fixture()
def charged(engine):
    """The charged record [A], uploaded through the real route."""
    client = upload_client(engine)
    assert upload(client, content=CHARGED_FILE, name="tradebook_charges.csv").status_code in (
        302,
        303,
    )
    return client


# ---------- gate 1: the page reads top to bottom ----------


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_the_page_reads_as_one_story_in_order(pages, path):
    said = words(content(pages[path][1]))
    beats = [
        "Counted from",
        "Where the money went",
        "Start here",
        "Your books",
        "more to look at",
        "The full report",
        "rows read",
        "No buy or sell calls, ever.",
    ]
    places = [said.find(b) for b in beats]
    assert -1 not in places, dict(zip(beats, places, strict=True))
    assert places == sorted(places), dict(zip(beats, places, strict=True))
    assert "The rest of your dial" not in said


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_the_count_and_the_result_open_the_page_in_one_line_each(pages, path):
    said = words(content(pages[path][1]))
    file = "the sample file" if path == "/sample" else "your file"
    assert re.search(rf"Counted from {file}: [\d,]+ trades over [\d,]+ trading days ", said), said[
        :300
    ]
    h1 = re.search(r'<h1 class="[^"]*home__verdict[^"]*">(.*?)</h1>', pages[path][1], re.S)
    assert h1 is not None
    assert re.fullmatch(
        r"Your trades (lost|made) ₹[\d,]+\.|Your trades came out level\.", words(h1[1])
    )


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_each_wedge_prints_a_figure_a_trade_or_a_count_and_only_the_centre_the_result(pages, path):
    html = pages[path][1]
    desktop = html.split('<div class="scope scope--desktop">', 1)[1].split("</svg>", 1)[0]
    wedges = re.findall(r'<a class="scope__slice[^"]*".*?</a>', desktop, re.S)
    assert len(wedges) == 4
    rupee = [w for w in wedges if "scope__figure--rupee" in w]
    assert rupee, "no wedge with a rupee figure"
    for w in rupee:
        assert ">a trade<" in w, words(w)
    for w in wedges:
        if "scope__figure--plain" in w:
            assert ">of 100<" in w, words(w)


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_where_the_money_went_is_one_scale_of_rows_then_the_parts_of_the_result(pages, path):
    html = content(pages[path][1])
    money = split(section(html, '<section class="home-money" id="money"'))[1]  # past its opener
    said = words(money)
    assert said.startswith("Where the money went")
    keys = re.findall(r'data-money="([^"]+)"', money)
    assert keys[-3:] == ["result", "held", "same-day"], keys
    assert (
        said.index("Your result") < said.index("Of your result:") < said.index("Held past the day")
    )
    assert said.index("Held past the day") < said.index("Closed the same day")
    assert money.count('class="home-money__track"') == len(keys)
    # the held position the headline used to name now sits under the held part
    assert re.search(r"held up to [\d,]+ days, made ₹[\d,]+\. Held past the day ›", said), said


def test_a_charged_record_reads_before_charges_and_charges_to_the_result(charged):
    html = content(charged.get("/mirror").text)
    money = section(html, '<section class="home-money" id="money"')
    said = words(money)
    assert re.findall(r'data-money="([^"]+)"', money) == ["before", "charges", "result"]
    # [A], by hand
    assert "Charges took ₹111. Before them, your trades made ₹1,500." in said
    assert re.search(
        r"Before charges \+₹1,500 Charges, calculated −₹111 Your result \+₹1,389", said
    ), said
    assert '<details class="home-charges">' not in html  # the old pill above the result is gone


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_start_here_says_its_two_sides_a_trade_with_bars_and_its_part_of_the_result(pages, path):
    lead = section(content(pages[path][1]), '<section class="home-lead"')
    said = words(lead)
    sides = re.findall(r'<p class="home-lead__side">(.*?)</p>', lead, re.S)
    assert len(sides) == 2
    for s in sides:
        assert re.search(r": [+−]₹[\d,]+ a trade [\d,]+ trades?", words(s)), words(s)
    assert lead.count('class="hero-split__track"') == 2
    assert re.search(
        r"Those [\d,]+ trades come to [+−]₹[\d,]+ of your result, [+−]₹[\d,]+\.", said
    ), said
    assert lead.count('class="btn') == 1


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_your_books_draw_each_bar_in_its_signs_colour_and_pool_with_one_control(pages, path):
    html = content(pages[path][1])
    books = html[html.index(">Your books<") : html.index("more to look at")]
    fills = re.findall(r'class="([^"]*books-chart__fill[^"]*)"', books)
    assert fills
    for cls in fills:
        assert re.search(r"books-chart__fill--(sign-)?(loss|gain|plain)", cls), cls
    assert "books-chart__worst" in books
    # no pill: on Scope home the pooled book's own row is the one way into its instruments
    assert '<details class="books-chart__other"' not in books


def _pooled_home() -> str:
    """Scope home over three option books, one of them two instruments pooled (SENSEX, BANKNIFTY,
    too few trades each for a book of their own), rendered as the route renders its template."""
    trips = [t(f"2026-01-{d:02d}", -100) for d in range(1, 21)]
    trips += [t(f"2026-03-{d:02d}", 50, "NIFTY") for d in range(1, 21)]
    trips += [t(f"2026-05-0{d}", -10, "SENSEX") for d in range(1, 4)]
    trips += [t(f"2026-05-0{d}", 5, "BANKNIFTY") for d in range(4, 6)]
    ctx = SF.record_context(trips)
    return (
        template_env()
        .get_template("scope/home.html")
        .render(
            title="Scope",
            imp=IMP,
            trade_count=len(trips),
            trading_day_count=len(ctx["days"].counts),
            **SF.home_context(ctx, IMP, frozenset()),
        )
    )


def test_a_pooled_book_opens_its_instruments_from_its_row_without_a_script():
    html = _pooled_home()
    row = re.search(
        r'<a class="link books-chart__pooled" href="#books-chart-other">([^<]+)</a>', html
    )
    assert row is not None and row[1] == "2 instruments, pooled ›"
    panel = html[html.index('id="books-chart-other"') - 200 :]
    assert '<details class="books-chart__other"' not in html  # no second control
    assert 'class="books-chart__other books-chart__other--target"' in panel
    assert re.search(r'<a class="link books-chart__other-close" href="#[^"]+">Close</a>', panel)


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_the_other_groups_each_say_a_label_one_sentence_and_one_link(pages, path):
    html = content(pages[path][1])
    rest = html[html.index('id="home-rest-title"') :]
    rest = rest[: rest.index("</ul>")]
    title = words(
        html[html.index('id="home-rest-title"') - 40 : html.index('id="home-rest-title"') + 80]
    )
    rows = re.findall(r'<li class="[^"]*home-rest__row[^"]*".*?</li>', rest, re.S)
    assert len(rows) == 3
    assert f"{['One', 'Two', 'Three'][len(rows) - 1]} more to look at" in title
    for row in rows:
        name = re.search(r'<p class="[^"]*home-rest__name[^"]*">([^<]+)</p>', row)
        go = re.search(
            r'<a class="link home-rest__go" href="[^"]+" aria-label="([^"]+)">([^<]+)</a>', row
        )
        assert name and go, words(row)
        # On the name's line, in fewer words; the full words stay its accessible name.
        assert go[2] == "Scope into it ›"
        assert go[1] == f"Scope into your {name[1].lower()}"
        assert row.count('class="body home-rest__said"') == 1


# ---------- gate 2: printed sums ----------


def _money(held: list[str], same: list[str], charge: str | None = None):
    from services.production.api import home_money  # new with this page

    trips = [
        t(f"2026-06-0{i + 1}", v, "INFY", is_option=False, held_days=2) for i, v in enumerate(held)
    ]
    trips += [t(f"2026-07-0{i + 1}", v, "INFY", is_option=False) for i, v in enumerate(same)]
    entries = []
    if charge is not None:
        entries = [
            waterfall.TripCharge(
                x.trip_id,
                x.exit_ts.date().isoformat(),
                x.net + Decimal(charge),
                "calculated",
                {"brokerage": Decimal(charge)},
            )
            for x in trips
        ]
    wf = waterfall.build(entries, trips)
    ctx = SF.record_context(trips, wf)
    return trips, ctx, home_money.beat(trips, ctx, wf, gross_only=charge is None)


def _rows(beat) -> dict[str, Decimal]:
    return {r["key"]: r["net"] for r in (*beat["rows"], *beat["parts"])}


def test_the_held_and_same_day_parts_add_up_to_the_result_as_printed():
    rows = _rows(_money(["100.40"] * 3, ["-50.45"] * 4)[2])  # [B]
    assert (rows["result"], rows["held"], rows["same-day"]) == (
        Decimal(99),
        Decimal(301),
        Decimal(-202),
    )


def test_parts_whose_own_cuts_miss_a_result_of_nothing_move_to_it():
    rows = _rows(_money(["0.20"] * 3, ["-0.15"] * 2)[2])  # [B], second record
    assert (rows["result"], rows["held"], rows["same-day"]) == (Decimal(0), Decimal(0), Decimal(0))


def test_before_charges_and_the_charges_come_to_the_result_as_printed():
    # [B] with 1.30 charged on each trade
    rows = _rows(_money(["100.40"] * 3, ["-50.45"] * 4, charge="1.30")[2])
    assert (rows["before"], rows["charges"], rows["result"]) == (
        Decimal(109),
        Decimal(-10),
        Decimal(99),
    )


def test_each_part_opens_a_list_whose_total_is_that_part():
    trips, ctx, beat = _money(["100.40"] * 3, ["-50.45"] * 4)  # [B]
    for part, query in (
        (Decimal(301), {"overnight": "overnight"}),
        (Decimal(-202), {"overnight": "same-day"}),
    ):
        assert TL.listing("risk", ctx, query, {})["net_total"] == part, query
    assert TL.listing("risk", ctx, {}, {})["net_total"] == Decimal(99)


def _books():
    return [
        t(f"2026-{m:02d}-{d:02d}", "-0.33", symbol)
        for symbol, m in (("CRUDEOIL", 6), ("NIFTY", 7))
        for d in range(1, 21)
    ]


def test_each_book_opens_a_list_whose_total_is_its_row():
    ctx = SF.record_context(_books())  # [C]
    assert TL.listing("risk", ctx, {"book": "Crude options"}, {})["net_total"] == Decimal(-6)
    assert TL.listing("risk", ctx, {"book": "NIFTY options"}, {})["net_total"] == Decimal(-7)


def _no_averages(html: str) -> str:
    """The page without its sentences of two sides a trade ("After a win, −₹192 a trade; after a
    loss, −₹97."): both figures there are averages of the trades they open."""
    return re.sub(
        r'<p class="body home-rest__said">(?:(?!</p>).)* a trade; .*?</p>', "", html, flags=re.S
    )


@pytest.mark.parametrize("path", ["/mirror", "/sample"])
def test_every_figure_on_the_page_that_is_not_a_trade_s_average_is_its_list_s_total(pages, path):
    client, html = pages[path]
    seen = 0
    for href, _, figure, _, after in FIGURE.findall(_no_averages(content(html))):
        if after.strip().startswith("a ") or "/trades" not in href:
            continue  # a per-trade figure opens the same trades; the line under it names their total
        listed = client.get(unescape(href)).text
        total = TOTAL.search(listed)
        assert total is not None, href
        assert total[1] == figure, (href, figure, total[1])
        seen += 1
    assert seen >= 5


def test_a_charged_record_s_figures_are_their_lists_totals(charged):
    html = _no_averages(content(charged.get("/mirror").text))
    for href, _, figure, _, after in FIGURE.findall(html):
        if after.strip().startswith("a ") or "/trades" not in href:
            continue
        total = TOTAL.search(charged.get(unescape(href)).text)
        assert total is not None and total[1] == figure, (href, figure)


# ---------- gate 3: the laptop's dial card ----------


def _declared(selector: str, media: str | None = None) -> dict[str, str]:
    text = re.sub(r"/\*.*?\*/", "", STORY_CSS.read_text(encoding="utf-8"), flags=re.S)
    if media is not None:
        blocks = re.findall(
            r"@media " + re.escape(media) + r"\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}", text
        )
        text = "".join(blocks)
    else:
        text = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", text)
    out: dict[str, str] = {}
    for sels, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        if selector in [" ".join(s.split()) for s in sels.split(",")]:
            for decl in body.split(";"):
                if ":" in decl:
                    k, v = decl.split(":", 1)
                    out[k.strip()] = v.strip()
    return out


def test_the_laptop_dial_card_holds_one_lockup_the_header_s():
    bar = _declared(".screen:has(> .stage--home) > .stage > .stage__bar", "(min-width: 1024px)")
    assert bar.get("display") == "none"


def test_the_laptop_dial_is_larger_than_mains_and_the_phone_s_is_not_touched():
    # On main a laptop's dial box is min(100%, 460px) (app.css, ".stage .scope"): at 1280 the card's
    # dial area is 560px wide, so the box stops at 460, the svg (40px of bleed each side) is 540
    # and the ring 319px across (measured). Scope home lets the box fill that area, up to 560px:
    # the svg 640, the ring 319 x 640 / 540 = 378px, 18% larger.
    box = _declared(".screen:has(> .stage--home) .stage .scope", "(min-width: 1024px)")
    assert box.get("width") == "min(100%, 560px)"
    assert _declared(".screen:has(> .stage--home) .stage .scope") == {}  # a phone keeps its dial


# ---------- gate 4: Home's money tile is one line into Scope's money beat ----------


def test_homes_money_tile_is_one_line_that_opens_where_the_money_went(charged):
    html = charged.get("/").text
    tile = re.search(r'<a class="hs-spot[^"]*" href="([^"]+)">(.*?)</a>', html, re.S)
    assert tile is not None
    assert tile[1] == "/mirror#money"
    assert words(tile[2]) == "Charges took ₹111 of your +₹1,389 result ›"  # [A]
    assert "hs-wf" not in html  # the money trio is said once, on Scope


def test_a_record_without_trade_times_and_the_sample_still_tell_the_story(engine):
    from tests.helpers import timeless_record as TR
    from tests.helpers.form_token import token_for

    client = upload_client(engine)
    response = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", ("global.csv", TR.GLOBAL_TEXT.encode(), "text/csv"))],
        follow_redirects=False,
    )
    assert response.status_code == 303
    html = client.get("/mirror")
    assert html.status_code == 200
    said = words(content(html.text))
    assert "Where the money went" in said and "Not in your file: trade times" in said
    assert worlds.signed_out().get("/sample").status_code == 200
