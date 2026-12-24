"""TICKET-1167: one trade prints one rupee figure everywhere, and Home's group line adds up.

Found in 1140's train-3 retest (Vishal, 4 Dec 2026, 1140 comments 17869 and 17877):

1. A day's first trade with a fractional rupee read ₹1 more in the day page's trade list than in
   the chart's caption, "The day as numbers", the worst-days fact and the Journal.
2. Home's "Option trades" line was ₹1 off the option books' own figures, and its "Stocks, ETFs
   and futures" line ₹1 off the Stocks and ETFs book.

The cause, in both: the same money was rounded twice, by two allocations of 1140's
``formatting.printed_parts``. The trade list moved the rupee a day's cuts were short of onto the
trade with the largest remainder, while the chart prints each trade as the step between two
printed running results. Home split the record two ways (options/others, and book by book), each
allocated on its own.

The one rule, 1140's helper unchanged:

* A trade's figure is the step between the printed running result before it and after it, the
  trades in the order they closed (``scope_map.trade_nets``, the "day as numbers" rule). A day's
  trades add up to the day's printed total by construction, and every page prints that figure.
  Pawan's ruling (comment 17888): "One trade, one printed figure, on every surface that names
  it." The figures are worked out over the whole record, day by day, and looked up, so a list of
  trades from several days (an hour, an outcome, the best five) prints each trade's day-page
  figure, and a list's total is the sum of its trades as printed.
* A book's figure is its part of the whole record (``formatting.printed_books``); a group line is
  the sum of its books as printed.

Every record is made up, with paise chosen so rounding each figure on its own differs by ₹1, and
every figure is read off the rendered page. Worked by hand in the comments.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api import routes_home as RH
from services.production.api import routes_mirror as RM
from services.production.api import scope_facts as SF
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.journal import generate as gen
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for
from tests.helpers.journals import PASSWORD
from tests.helpers.upload import CSRF, sign_up

IST = ZoneInfo("Asia/Kolkata")
D = Decimal
MONEY = re.compile(r"([+−]?)₹([\d,]+(?:\.\d+)?)")


def text(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def rupee(written: str) -> Decimal:
    m_ = MONEY.fullmatch(written.strip())
    assert m_, f"not a rupee figure: {written!r}"
    value = D(m_.group(2).replace(",", ""))
    return -value if m_.group(1) == "−" else value


# ---------- one trade, one figure ----------
#
# 1 Sep 2026, in the order the trades opened and closed:
#   A  09:15 to 10:38  +123.50   running +123.50, printed +₹123
#   B  11:00 to 11:30   −50.00   running  +73.50, printed  +₹73
#   C  12:00 to 12:30    +0.50   running  +74.00, printed  +₹74
# The day +74.00, printed +₹74. Each trade cut on its own: +₹123, −₹50, ₹0 = ₹73, a rupee short.
# Before: the list gave that rupee to the largest remainder (A and C tie at 0.50, the earlier
# takes it), so A read +₹124 in the list and +₹123 everywhere else; C read +₹0.50 on its Journal
# card and ₹0 in the list. Now each trade is the step between the printed running results
# either side of it: A +₹123 (0 to 123), B −₹50 (123 to 73), C +₹1 (73 to 74), on every page.
# 2 Sep 2026: three trades of −10.00, so the record has two days and two Journals.
DAY = "2026-09-01"
TRADES = [
    ("A", "2026-09-01T09:15", "2026-09-01T10:38", "123.50"),
    ("B", "2026-09-01T11:00", "2026-09-01T11:30", "-50.00"),
    ("C", "2026-09-01T12:00", "2026-09-01T12:30", "0.50"),
    ("D", "2026-09-02T09:30", "2026-09-02T09:40", "-10.00"),
    ("E", "2026-09-02T10:30", "2026-09-02T10:40", "-10.00"),
    ("F", "2026-09-02T11:30", "2026-09-02T11:40", "-10.00"),
]
SAID = {"A": D(123), "B": D(-50), "C": D(1)}  # each trade's one figure, by hand
LOGIN = "one-figure"


def seed(engine, login: str, trades: list[tuple[str, str, str, str]]) -> TestClient:
    """A trader whose record is ``trades``, read by the real loader, with his Journals written;
    signed in."""
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="One figure",
            login_id=login,
            password_hash=auth.hash_password(PASSWORD),
            created_at=datetime.now(UTC),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="e" * 64,
            original_name="f.csv",
            size=1,
            stored_path="/tmp/f",
            uploaded_at=datetime.now(UTC),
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
            code_version="fixturesha",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=len(trades),
            rows_parsed=len(trades),
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(trades),
            density_default_unit="day",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for tid, opened, closed, net in trades:
            entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
            leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=tid,
                    trading_day=entry.date().isoformat(),
                    exchange="MCX",
                    symbol="WIDGETOIL",
                    segment="OPT",
                    direction="LONG",
                    entry_ts=entry,
                    exit_ts=leave,
                    quantity=100,
                    entry_price=D(100),
                    exit_price=D(100),
                    gross=D(net),
                    fees=D(0),
                    net=D(net),
                    fees_available=False,
                    risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
                )
            )
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.DIAGNOSIS,
                scope="v1",
                terms_version=CONSENT_TEXT.version,
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="x" * 100,
            )
        )
        sess.commit()
        trips, current = loader.load_for(sess, trader)
        gen.generate(sess, trader=trader, imp=current, trips=trips)
        sess.commit()
    client = TestClient(create_app())
    csrf = token_for(client)
    client.post(
        "/login",
        data={"login_id": login, "password": PASSWORD, "csrf_token": csrf},
        follow_redirects=False,
    )
    return client


@pytest.fixture()
def seeded(engine):
    return seed(engine, LOGIN, TRADES)


def _list_rows(html: str) -> dict[str, Decimal]:
    """The day page's trade list: each row's Result, by the time the trade opened."""
    out = {}
    for row in re.findall(r'<div class="trade__row">(.*?)</div>', html, re.DOTALL):
        cells = re.findall(r"<span[^>]*>(.*?)</span>", row, re.DOTALL)
        out[text(cells[1])] = rupee(text(cells[-1]))
    return out


OPENED = {"A": "09:15", "B": "11:00", "C": "12:00"}
CLOSED = {"A": "10:38", "B": "11:30", "C": "12:30"}


def _table_rows(html: str) -> dict[str, Decimal]:
    """ "The day as numbers": each row's Result, by the time the trade closed."""
    table = re.search(
        r"<caption>The day, trade by trade, as each closed</caption>(.*?)</table>", html, re.DOTALL
    )
    assert table, "the day page has its table"
    rows = [
        [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.DOTALL)]
        for r in re.findall(r"<tr>(.*?)</tr>", table.group(1), re.DOTALL)
        if "<td" in r
    ]
    return {r[0]: rupee(r[2]) for r in rows}


def test_the_day_pages_list_prints_each_trade_as_the_chart_does(seeded):
    html = seeded.get(f"/mirror/day/{DAY}").text
    listed = _list_rows(html)
    tabled = _table_rows(html)
    assert {k: listed[OPENED[k]] for k in SAID} == SAID, listed
    assert {k: tabled[CLOSED[k]] for k in SAID} == SAID, tabled
    # The caption's best is A's running result, A alone: the same +₹123.
    assert re.search(r"Up ₹123 at 10:38 at best", text(html)), text(html)[:800]
    # The list still adds up to the day's total as printed (1140).
    head = re.search(r'<div class="trades__title">(.*?)</div>', html, re.DOTALL).group(1)
    assert rupee(text(head).split("·")[-1]) == D(74) == sum(listed.values())


def test_the_worst_days_fact_prints_the_first_trade_as_the_day_page(seeded):
    body = text(seeded.get("/mirror/fact/worst-days").text)
    assert re.search(r"First trade \+₹123, then 2 more trades", body), body[:1500]


def _journal_id(engine) -> int:
    with make_session(engine) as sess:
        return next(
            j.id
            for j in sess.scalars(select(m.Journal)).all()
            if j.period_start == DAY == j.period_end
        )


def test_the_journal_prints_each_trade_as_the_day_page(seeded, engine):
    journal_id = _journal_id(engine)
    html = seeded.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in html:  # he says yes, and the day's cards open
        seeded.post(
            f"/journals/{journal_id}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(html).group(1)},
        )
    # TICKET-1390: each trade is a row of the day's timeline - its time, its name, its net -
    # shown once the taps are skipped.
    html = seeded.get(f"/journals/{journal_id}?then=day").text
    carded = {}
    for head in re.findall(r'<li class="jx-tl__trade"[^>]*>(.*?)</li>', html, re.DOTALL):
        said = text(head)
        opened = re.match(r"(\d\d:\d\d)", said)
        figure = re.search(r"(" + MONEY.pattern + ")", said)
        carded[opened.group(1)] = rupee(figure.group(1))
    assert set(OPENED.values()) <= set(carded), (carded, text(html)[:1500])
    assert {k: carded[OPENED[k]] for k in SAID} == SAID, carded


# ---------- Home's group line beside its books ----------
#
# Three books of 20 trades each (a chip of its own needs 20), all ₹0 but one:
#   NIFTY options      one +10.50   book +10.50, cut +₹10
#   BANKNIFTY options  one +20.50   book +20.50, cut +₹20
#   Stocks and ETFs    one  +5.00   book  +5.00, cut  +₹5
# The record +36.00, printed +₹36. Before: the split was allocated on its own (options +31.00 =
# +₹31, others +₹5) and each book chip printed its own cut, so the option books read ₹30 beside
# "Option trades +₹31", and the chips ₹35 beside All's +₹36. Now the books are the parts of the
# record (1140's printed_parts: cuts 10, 20, 5 are a rupee short; NIFTY and BANKNIFTY tie at 0.50
# and the earlier book, NIFTY, takes it): +₹11, +₹20, +₹5. The option trades line is their sum,
# +₹31, and stocks, ETFs and futures +₹5.


def _trip(tid: str, day: int, net: str, symbol: str, option: bool) -> mx.Trip:
    entry = datetime(2026, 3, day, 9, 30, tzinfo=IST)
    leave = datetime(2026, 3, day, 9, 50, tzinfo=IST)
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=1200,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=option,
        lines=(mx.TradeLine(symbol, "OPT" if option else "EQ", "Buy", 1, None, None, D(net)),),
    )


def _book(symbol: str, option: bool, net: str) -> list[mx.Trip]:
    return [
        _trip(f"{symbol}{i}", 2 + i, net if i == 0 else "0.00", symbol, option) for i in range(20)
    ]


BOOKS = (
    _book("NIFTY", True, "10.50")
    + _book("BANKNIFTY", True, "20.50")
    + _book("WIDGETETF", False, "5.00")
)


@pytest.fixture()
def home(engine, monkeypatch):
    client = sign_up(TestClient(create_app()), engine, "C-1", "visitor")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    real = RM.load_record

    def load(request):
        early, got = real(request)
        if early is not None:
            return early, got
        _trips, imp, _context = got
        return None, (BOOKS, imp, SF.record_context(BOOKS))

    monkeypatch.setattr(RM, "load_record", load)
    real_load_for = RH.loader.load_for

    def load_for(sess, trader):
        _trips, imp = real_load_for(sess, trader)
        return BOOKS, imp

    monkeypatch.setattr(RH.loader, "load_for", load_for)
    return client


def _whole(html: str) -> Decimal:
    """Account progress's Net P&L: the whole record (TICKET-1362; it was the How card's first
    figure)."""
    fig = re.search(r'<span class="hs-kpi__fig[^"]*">(.*?)</span>', html, re.DOTALL)
    assert fig, "Account progress has its figures"
    return rupee(text(fig.group(1)))


def _book(html: str) -> Decimal:
    """The chart's last value under a book chip: that book's own result, as its tag prints it."""
    svg = re.search(r'<svg class="hy-chart hs-candles hs-candles--phone.*?</svg>', html, re.S)
    tag = re.findall(r'class="hy-last-text[^"]*"[^>]*>([^<]+)<', svg.group(0))
    assert tag, "the chart has its last value"
    return rupee(text(tag[-1]))


def _after(body: str, words: str) -> Decimal:
    m_ = re.search(re.escape(words) + r"\s*(" + MONEY.pattern + r")", body)
    assert m_, f"no figure after {words!r} in: {body[:800]}"
    return rupee(m_.group(1))


def test_homes_group_lines_are_their_books_as_printed(home):
    """TICKET-1242, then TICKET-1362: "/" opens with Account progress; its Net P&L is the record
    and each book chip's chart ends at that book's own figure, and the books add up to it."""
    page = home.get("/").text
    body = text(page)
    # TICKET-1362: Net P&L reads the whole record under every chip; a chip moves the chart, so
    # each book's figure is its chart's last value.
    books = {
        b: _book(home.get(f"/?book={b}&tf=m").text)
        for b in ("nifty-options", "banknifty-options", "stocks-and-etfs")
    }
    assert _whole(page) == D(36)
    assert books == {"nifty-options": D(11), "banknifty-options": D(20), "stocks-and-etfs": D(5)}, (
        books
    )
    assert sum(books.values()) == _whole(page)  # the books still add up to the record (1140)
    assert "Option trades" not in body  # the split card left Home with the verdict card


def test_the_verdict_sentence_and_scope_home_print_the_same_books(home):
    body = text(home.get("/mirror").text)
    said = re.search(
        r"Your option trades made (\S+) \. Your stock, ETF and futures trades made (\S+) \.", body
    )
    assert said, body[:600]
    section = body.split("Your books", 1)[1].split("Four chapters", 1)[0]
    books = {
        name: _after(section, name)
        for name in ("NIFTY options", "BANKNIFTY options", "Stocks and ETFs")
    }
    assert books == {"NIFTY options": D(11), "BANKNIFTY options": D(20), "Stocks and ETFs": D(5)}, (
        books
    )
    assert rupee(said.group(1)) == books["NIFTY options"] + books["BANKNIFTY options"]
    assert rupee(said.group(2)) == books["Stocks and ETFs"]


# ---------- one trade, every surface that names it ----------
#
# Pawan's ruling on 1167 (comment 17888): "One trade, one printed figure, on every surface that
# names it." X is the trade. 2 Mar 2026, by the time each trade closed:
#   P  opened 10:00, closed 10:05    +0.50   running   +0.50, printed    ₹0
#   X  opened 09:15, closed 10:38  +123.50   running +124.00, printed +₹124
#   L  opened 11:00, closed 11:30  −500.00   running −376.00, printed −₹376
# X's one figure is the step from ₹0 to +₹124: +₹124 (its own cut would be +₹123). X opened
# first, so it is the worst day's "first trade" (worst-days fact, reveal); it is the best trade
# (money fact's best five); it opened in the 09:00 hour without P, so a list grouped by hour that
# rounded within its group would print it +₹123. 3 Mar 2026: three trades of −10.00.
# Every list's total is the sum of its trades as printed.
EVERY_DAY = "2026-03-02"
EVERY = [
    ("X", "2026-03-02T09:15", "2026-03-02T10:38", "123.50"),
    ("P", "2026-03-02T10:00", "2026-03-02T10:05", "0.50"),
    ("L", "2026-03-02T11:00", "2026-03-02T11:30", "-500.00"),
    ("Q", "2026-03-03T09:30", "2026-03-03T09:40", "-10.00"),
    ("R", "2026-03-03T10:30", "2026-03-03T10:40", "-10.00"),
    ("S", "2026-03-03T11:30", "2026-03-03T11:40", "-10.00"),
]
X_FIGURE = D(124)


def _trade_rows(html: str) -> list[tuple[str, str, Decimal]]:
    """Every trade row the trades macro drew: (in, out, Result)."""
    out = []
    for row in re.findall(r'<div class="trade__row">(.*?)</div>', html, re.DOTALL):
        cells = [text(c) for c in re.findall(r"<span[^>]*>(.*?)</span>", row, re.DOTALL)]
        out.append((cells[1], cells[2], rupee(cells[-1])))
    return out


def _x_in(html: str, where: str) -> Decimal:
    found = [
        net for opened, closed, net in _trade_rows(html) if (opened, closed) == ("09:15", "10:38")
    ]
    assert found, f"{where}: X is not listed"
    assert len(set(found)) == 1, (where, found)
    return found[0]


def _totals_apart(html: str, where: str) -> list:
    """Each list whose total beside it is not the sum of its trades as printed."""
    apart = []
    for group in re.findall(r'<section class="trades__group">(.*?)</section>', html, re.DOTALL):
        head = text(re.search(r'<div class="trades__title">(.*?)</div>', group, re.DOTALL).group(1))
        rows = [net for _i, _o, net in _trade_rows(group)]
        if rupee(head.split("·")[-1]) != sum(rows):
            apart.append((where, head, rows))
    return apart


def test_one_trade_prints_one_figure_on_every_surface_that_names_it(engine):
    client = seed(engine, "every-surface", EVERY)
    seen: dict[str, Decimal] = {}
    apart: list = []

    day = client.get(f"/mirror/day/{EVERY_DAY}").text
    seen["day page: the trade list"] = _x_in(day, "day page")
    apart += _totals_apart(day, "day page")
    seen["day page: the day as numbers"] = _table_rows(day)["10:38"]

    worst = client.get("/mirror/fact/worst-days").text
    went = re.search(r"First trade (" + MONEY.pattern + r"), then", text(worst))
    assert went, text(worst)[:1500]
    seen["worst-days fact: the day's first trade"] = rupee(went.group(1))
    seen["worst-days fact: the day's trade list"] = _x_in(worst, "worst-days fact")
    apart += _totals_apart(worst, "worst-days fact")

    money = client.get("/mirror/fact/money").text
    seen["money fact: best five"] = _x_in(money, "money fact")
    best = re.search(
        r'<h3 class="ranked-list__title">Best five</h3>(.*?)</section>', money, re.DOTALL
    )
    came = re.search(r"Your best five trades came to (" + MONEY.pattern + ")", text(money))
    assert best and came, text(money)[:1500]
    if rupee(came.group(1)) != sum(n for _i, _o, n in _trade_rows(best.group(1))):
        apart.append(("money fact: best five came to", came.group(1), _trade_rows(best.group(1))))

    for key in ("money", "clock", "math", "worst-days", "busiest", "run", "risk", "hidden"):
        listed = client.get(f"/mirror/fact/{key}/trades")
        if listed.status_code != 200 or "09:15" not in listed.text:
            continue
        seen[f"/mirror/fact/{key}/trades"] = _x_in(listed.text, key)
        apart += _totals_apart(listed.text, key)
    assert "/mirror/fact/clock/trades" in seen, "a list grouped by hour names X"

    journal_id = next(
        j.id
        for j in _journals(engine, "every-surface")
        if j.period_start == EVERY_DAY == j.period_end
    )
    page = client.get(f"/journals/{journal_id}").text
    if "Do you remember this day?" in page:
        client.post(
            f"/journals/{journal_id}/remember",
            data={"answer": "yes", "csrf_token": CSRF.search(page).group(1)},
        )
    page = client.get(f"/journals/{journal_id}?then=day").text  # the day's timeline (1390)
    cards = {
        text(h)[:5]: text(h)
        for h in re.findall(r'<li class="jx-tl__trade"[^>]*>(.*?)</li>', page, re.DOTALL)
    }
    seen["Journal: the trade's card"] = rupee(
        re.search(r"(" + MONEY.pattern + ")", cards["09:15"]).group(1)
    )

    reveal = text(client.get("/mirror/reveal").text)
    first = re.search(r"your first trade (?:made|lost) (" + MONEY.pattern + ")", reveal)
    assert first, reveal[:1500]
    seen["reveal: the worst day's first trade"] = rupee(first.group(1))

    assert seen == dict.fromkeys(seen, X_FIGURE), seen
    assert not apart, apart


def _journals(engine, login: str) -> list[m.Journal]:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login)).one()
        return list(sess.scalars(select(m.Journal).where(m.Journal.trader_id == trader.id)).all())
