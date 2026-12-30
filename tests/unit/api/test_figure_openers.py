"""Every card says how its figures are worked, and the trader can check them himself.

The gate, as amended on the ticket (comment 19455):
* Home and Scope's first page: one "How it's worked ›" opener per card, at its top right, and no
  ⓘ left; inside, each registered figure's plain line, rows and rounding, read from the registry.
* "Check it yourself ›" downloads one CSV for one figure: the rows it counts, the fields its
  formula reads, and a header naming the formula in "PlusEV notation". No page or file says
  "qlib". The file is the signed-in trader's own rows only.
* Worked by hand: the rows of three files (Net P&L, charges, and the same-day Batting average)
  added up as their header says give the figure the page prints.
* The signed caveats seen on a page today stay on it, outside every opener.

Every record here is made up, through the real upload.

Record M (money), two Dhan trades on 1 Oct 2024, 100 units each, MCX options, worked by hand
from rates.yaml and brokerage.yaml (the same two trades as TICKET-1413's test, worked there):
    A  bought at 50.00, sold at 43.00: before charges -700.00, charges 54.098106
    B  bought at 60.00, sold at 63.00: before charges +300.00, charges 56.611366
    Before charges: -700 + 300 = -400.00.
    Charges: 54.098106 + 56.611366 = 110.709472.
    After charges (Net P&L): -400.00 - 110.709472 = -510.709472, printed once half away from
    zero: -511. Charges in all (Before less After, each printed): -400 - (-511) = 111. The
    calculated charges added up, printed once: 110.709472 to 111.

Record S (same day), 30 trades bought and sold on 1 Oct 2024 and 2 held from 1 to 3 Oct:
    the same-day trades: 12 winners (bought 50, sold 60: +1,000 before charges, about 55 of
    charges) and 18 losers (bought 60, sold 50); the two held trades are winners.
    Batting average over same-day trades: 12 / (12 + 18) x 100 = 40, written "40 of 100".
    Over every trade it would be 14 / 32 x 100 = 43.75, written 44: the file must not hold them.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest

from services.production.mirror import figure_registry as FR
from tests.helpers import timeless_record as TR
from tests.helpers.form_token import token_for
from tests.helpers.openers import main_of, said, split
from tests.helpers.upload import another_trader, upload, upload_client, upload_engine

D = Decimal
HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
CONTRACT = "WIDGETOIL 17 OCT 6950 CALL"


def _row(day: str, at: str, side: str, price: int, contract: str = CONTRACT) -> str:
    return (
        f"{day},{at},{contract},{side},INTRADAY,MCX,Commodity,100,{price}.00,{price * 100}.00,"
        "Traded"
    )


RECORD_M = (
    "\n".join(
        (
            HEADER,
            _row("2024-10-01", "10:00:00", "BUY", 50),
            _row("2024-10-01", "10:30:00", "SELL", 43),
            _row("2024-10-01", "11:00:00", "BUY", 60),
            _row("2024-10-01", "11:30:00", "SELL", 63),
        )
    )
    + "\n"
).encode()


def _record_s() -> bytes:
    rows = [HEADER]
    for i in range(30):
        buy, sell = (50, 60) if i < 12 else (60, 50)
        at = 9 * 60 + 15 + i * 10  # every 10 minutes from 09:15, each open 5 minutes
        opened = f"{at // 60:02d}:{at % 60:02d}:00"
        closed = f"{(at + 5) // 60:02d}:{(at + 5) % 60:02d}:00"
        rows += [_row("2024-10-01", opened, "BUY", buy), _row("2024-10-01", closed, "SELL", sell)]
    for i, strike in enumerate((7000, 7050)):
        contract = f"WIDGETOIL 17 OCT {strike} CALL"
        rows += [
            _row("2024-10-01", f"14:0{i}:00", "BUY", 50, contract),
            _row("2024-10-03", f"10:0{i}:00", "SELL", 60, contract),
        ]
    return ("\n".join(rows) + "\n").encode()


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def sent(client, content: bytes):
    assert upload(client, content=content, name="made-up.csv").status_code in (302, 303)
    return client


def get(client, path: str) -> str:
    page = client.get(path)
    assert page.status_code == 200, (path, page.status_code)
    return page.text


def parse(text: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    """A check file's header block, by its labels, and its rows, by their column names."""
    head, body = text.split("\r\n\r\n", 1)
    header = {r[0].removeprefix("# "): r[1] for r in csv.reader(io.StringIO(head)) if r}
    return header, list(csv.DictReader(io.StringIO(body)))


def download(client, key: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    r = client.get(f"/check/{key}.csv")
    assert r.status_code == 200, (key, r.status_code)
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    return parse(r.text)


def half_away(x: Decimal) -> int:
    return int(x.quantize(D(1), rounding=ROUND_HALF_UP))


def rupees(text: str) -> int:
    """A printed rupee figure as a number: −₹511 is -511."""
    return int(text.replace("\u2212", "-").replace("₹", "").replace(",", "").strip())


def the_card(page: str, marker: str) -> str:
    start = page.index(marker)
    return page[start : page.index("</section>", start)]


# ---------- one opener per card, no ⓘ, the registry's words ----------


def test_homes_cards_each_have_one_opener_and_no_info_icon(client):
    """Each card that had an ⓘ, or prints a figure the registry has written, has one opener; no
    card has two."""
    page = get(sent(client, RECORD_M), "/")
    assert "ⓘ" not in page and 'class="hs-i"' not in page
    main = main_of(page)
    sections = re.split(r"(?=<section )", main)[1:]
    count = {re.search(r'class="([^"]*)"', s).group(1): len(split(s)[0]) for s in sections}
    assert count["hs-ap on-navy"] == 1
    assert count["card hs-sec hs-numbers hn"] == 1
    assert max(count.values()) == 1, count


def test_the_navy_cards_opener_sits_under_the_chips_and_outside_the_dial_stage(client):
    main = main_of(get(sent(client, RECORD_M), "/"))
    card = the_card(main, 'class="hs-ap on-navy"')
    opener = split(card)[0][0]
    assert card.index("</div>") < card.index(opener), "after the head with its chips"
    assert card.index(opener) < card.index('class="hs-kpis"'), "and before the figures"


def test_an_opener_reads_its_words_from_the_registry(client):
    page = get(sent(client, RECORD_M), "/")
    opener = split(the_card(main_of(page), 'class="hs-ap on-navy"'))[0][0]
    net = FR.entry("net-pnl")
    for words in (net.plain, net.rows, net.rounding):
        assert words in said(opener), words
    assert 'href="/check/net-pnl.csv"' in opener


def test_charges_lines_that_sat_under_the_kpis_are_in_the_navy_cards_opener(client):
    page = get(sent(client, RECORD_M), "/")
    main = main_of(page)
    openers, rest = split(main)
    navy = said(openers[0])
    assert "Charges (calculated, not from your broker): ₹111." in navy
    assert "Change your brokerage" in navy
    assert "Charges (calculated" not in said(rest)
    assert "See before charges" not in page, "the tap it was behind is gone: it is in the opener"


def test_know_your_numbers_opener_says_how_every_tile_is_worked(client):
    """Each of Home's tiles has its registry line in the section's one opener, named as the tile
    names it."""
    card = the_card(main_of(get(sent(client, RECORD_M), "/")), 'class="card hs-sec hs-numbers hn"')
    opener = said(split(card)[0][0])
    tiled = [e for e in FR.ENTRIES if e.tiles]
    assert {t for e in tiled for t in e.tiles} >= {"Win/loss ratio", "Gross P&L", "Charges"}
    for e in tiled:
        assert f"{e.tiles[0]} {e.plain}" in opener, e.key


def _record_days(n: int) -> bytes:
    """One same-day winner on each of ``n`` days from 10 Sep 2024, before the contract expires."""
    rows = [HEADER]
    for i in range(n):
        day = (date(2024, 9, 10) + timedelta(days=i)).isoformat()
        rows += [_row(day, "10:00:00", "BUY", 50), _row(day, "10:30:00", "SELL", 60)]
    return ("\n".join(rows) + "\n").encode()


def test_your_last_30_trading_days_opener_says_how_per_trade_is_worked(client):
    page = get(sent(client, _record_days(31)), "/")
    card = the_card(main_of(page), 'class="hs-sec hs-lately"')
    (opener,) = split(card)[0]
    e = FR.entry("recent-per-trade")
    for words in (e.plain, e.rows, e.rounding):
        assert words in said(opener), words


def test_scopes_money_card_has_one_opener_on_its_heading_line(client):
    page = get(sent(client, RECORD_M), "/mirror")
    card = the_card(main_of(page), 'class="home-money"')
    openers, rest = split(card)
    assert len(openers) == 1
    assert (
        card.index('id="home-money-title"')
        < card.index(openers[0])
        < card.index("home-money__bars")
    )
    assert "Charges (calculated, not from your broker): ₹111." in said(openers[0])
    assert "How the charges were counted" not in page, "its lines moved into the opener"
    assert FR.entry("net-pnl").plain in said(openers[0])


def test_the_other_groups_say_scope_into_it_and_keep_their_full_words(client):
    page = get(sent(client, RECORD_M), "/mirror")
    for link in re.findall(r'<a class="link home-rest__go"[^>]*>[^<]*</a>', page):
        assert re.search(r'aria-label="Scope into your [^"]+"', link), link
        assert link.endswith(">Scope into it ›</a>"), link


# ---------- gate 4 (qlib) and the file's header ----------


PAGES = ("/", "/mirror", "/mirror/fact/charges", "/mirror/fact/math", "/mirror/chapter/1")


def test_no_page_or_file_names_qlib(client):
    sent(client, RECORD_M)
    for path in PAGES:
        assert "qlib" not in get(client, path).lower(), path
    for key in ("net-pnl", "charges", "before-charges", "money-line-charges", "win-rate"):
        text = client.get(f"/check/{key}.csv").text
        assert "qlib" not in text.lower(), key
        assert f"# Formula ({FR.NOTATION_LABEL})" in text, key
        assert "PlusEV notation" in text, key


def test_the_files_header_names_the_figure_its_formula_its_rows_and_its_rounding(client, engine):
    sent(client, RECORD_M)
    header, _ = download(client, "net-pnl")
    e = FR.entry("net-pnl")
    assert header["Figure"] == e.name
    assert header["How it's worked"] == e.plain
    assert header["Formula (PlusEV notation)"] == e.notation
    assert header["Rows"] == e.rows
    assert header["Rounding"] == e.rounding
    assert header["Import"].isdigit() and header["Scope version"]
    assert "spreadsheet or tool you trust" in header["Check"]
    for never in ("send", "upload", "share", "email", "AI"):
        assert never not in header["Check"], never


# ---------- gate 3: his own rows only ----------


def test_the_file_holds_only_the_signed_in_traders_own_rows(client, engine):
    sent(client, RECORD_M)
    mine, mine_rows = download(client, "net-pnl")
    other = another_trader(client, engine, "other-trader")
    theirs, their_rows = download(other, "net-pnl")
    assert theirs["Import"] != mine["Import"]
    assert {r["opened"][:10] for r in their_rows} == {"2026-10-14"}, "the other file's day"
    assert "2024-10-01" not in other.get("/check/net-pnl.csv").text, "none of his trades"
    assert len(their_rows) == 2 and len(mine_rows) == 2
    mine_again, _ = download(client, "net-pnl")
    assert mine_again["Import"] == mine["Import"], "his file still reads his own record"


def test_the_file_says_no_secret_and_no_internal_id_but_the_imports(client):
    sent(client, RECORD_M)
    text = client.get("/check/net-pnl.csv").text
    for never in ("rikk", "trader", "trip_id", "csrf", "password", "token", "@"):
        assert never not in text.lower(), never
    _, rows = parse(text)
    assert set(rows[0]) == {"opened", "closed", "symbol", "held_past_day", "net"}


def test_signed_out_there_is_no_file(client, engine):
    sent(client, RECORD_M)
    client.cookies.clear()
    r = client.get("/check/net-pnl.csv", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_a_figure_with_no_file_is_not_found(client):
    sent(client, RECORD_M)
    assert client.get("/check/no-such-figure.csv").status_code == 404
    assert client.get("/check/day-trades-group.csv").status_code == 404


# ---------- gate 4: worked by hand, the rows give the printed figure ----------


def test_net_pnl_its_rows_added_up_are_homes_figure(client):
    page = get(sent(client, RECORD_M), "/")
    header, rows = download(client, "net-pnl")
    exact = sum((D(r["net"]) for r in rows), D(0))
    assert exact == D("-510.709472")  # by hand, above
    assert half_away(exact) == -511
    kpi = re.search(r'hs-kpi--net".*?hs-kpi__fig[^>]*>([^<]+)<', page, re.DOTALL).group(1)
    assert rupees(kpi) == -511
    assert header["Scope printed"] == "-511"


def test_charges_in_all_before_less_after_each_printed_is_the_charges_pages_figure(client):
    page = get(sent(client, RECORD_M), "/mirror/fact/charges")
    header, rows = download(client, "charges")
    before = sum((D(r["gross"]) for r in rows), D(0))
    after = sum((D(r["net"]) for r in rows), D(0))
    assert (before, after) == (D("-400.00"), D("-510.709472"))  # by hand, above
    assert half_away(before) - half_away(after) == 111
    shown = re.search(r"Charges in all: <span class=\"num\">([^<]+)</span>", page).group(1)
    assert rupees(shown) == 111
    assert header["Scope printed"] == "111"


def test_homes_charges_line_is_the_charges_pages_figure(client):
    page = get(sent(client, RECORD_M), "/")
    header, rows = download(client, "money-line-charges")
    # Home's line prints the charges page's figure: Before and After charges each rounded once,
    # half away from zero, and the charges their difference. By hand, above: -400.00 rounds to
    # -400 and -510.709472 to -511, so -400 - (-511) = 111.
    before = sum((D(r["gross"]) for r in rows), D(0))
    after = sum((D(r["net"]) for r in rows), D(0))
    assert (before, after) == (D("-400.00"), D("-510.709472"))
    assert half_away(before) - half_away(after) == 111
    assert "Charges (calculated, not from your broker): ₹111." in said(page)
    assert header["Scope printed"] == "111"


def test_batting_average_counts_same_day_trades_only_and_is_homes_figure(client):
    page = get(sent(client, _record_s()), "/")
    header, rows = download(client, "win-rate")
    assert header["Rows"] == FR.SAME_DAY_ONLY
    assert len(rows) == 30 and {r["held_past_day"] for r in rows} == {"no"}
    wins = sum(1 for r in rows if D(r["net"]) > 0)
    losses = sum(1 for r in rows if D(r["net"]) < 0)
    assert (wins, losses) == (12, 18)  # by hand, above
    assert D(wins) / D(wins + losses) * 100 == 40
    kpi = re.search(
        r"Batting average</span>\s*<span class=\"hs-kpi__fig num\">([^<]+)<", page
    ).group(1)
    assert D(kpi.split(" of ")[0]) == 40
    assert header["Scope printed"].split(" of ")[0] in ("40", "40.0")


# ---------- gate 3 (decision 6): signed caveats seen today stay seen ----------


def test_a_mixed_records_contract_days_line_stays_on_the_page(engine):
    client = upload_client(engine)
    r = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[
            ("file", ("TRADE_HISTORY_CSV_made_up.csv", TR.MIXED_TRADE_TEXT.encode(), "text/csv")),
            ("file", ("global.csv", TR.GLOBAL_TEXT.encode(), "text/csv")),
        ],
        follow_redirects=False,
    )
    assert r.status_code == 303
    for path in ("/", "/mirror"):
        openers, rest = split(main_of(get(client, path)))
        assert "Scope counts contract-days on those days" in said(rest), path
        assert "Scope counts contract-days on those days" not in said(" ".join(openers)), path
    openers, rest = split(main_of(get(client, "/")))
    assert "with no times" in said(rest) and "with no times" not in said(" ".join(openers))


# ---------- gate 1: it works with no script ----------


@pytest.mark.parametrize("path", ["/", "/mirror"])
def test_every_opener_is_a_details_element_closed_until_he_asks(client, path):
    openers, _ = split(main_of(get(sent(client, RECORD_M), path)))
    assert openers
    for o in openers:
        assert re.match(r'<details class="fx[^"]*"[^>]*>\s*<summary class="fx__open"', o)
        assert " open" not in o.split(">", 1)[0] and "<script" not in o


def test_a_text_cell_never_reads_as_a_spreadsheet_formula():
    """A symbol is his broker's text; a cell starting =, +, - or @ would run as a formula in a
    spreadsheet, so it is written as text. Figures stay numbers, minus signs and all."""
    from services.production.api import figure_opener as FO

    assert FO.as_text("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert FO.as_text("@SUM(1)") == "'@SUM(1)"
    assert FO.as_text("NIFTY 25000 CE") == "NIFTY 25000 CE"


def test_a_record_counted_in_contract_days_gets_no_line_that_says_trades(engine):
    """The registry's lines speak of trades. A Global-only record counts contract-days, so its
    openers keep only their own signed words, and it has no file, until the registry says them
    in its unit."""
    client = upload_client(engine)
    r = client.post(
        "/upload",
        data={"csrf_token": token_for(client), "broker": "dhan"},
        files=[("file", ("global.csv", TR.GLOBAL_TEXT.encode(), "text/csv"))],
        follow_redirects=False,
    )
    assert r.status_code == 303
    for path in ("/", "/mirror"):
        openers, _ = split(main_of(get(client, path)))
        assert FR.entry("net-pnl").plain not in said(" ".join(openers)), path
    assert client.get("/check/net-pnl.csv").status_code == 404
