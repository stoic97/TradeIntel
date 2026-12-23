"""TICKET-899: The minute before you bought, a fact page (key ``before``, chapter 2).

Pins the gate and the rulings 17996 (Q1 a, Q2 b, Q3 a+c, Q4 a) and 17136, against the wording
draft of 17997, signed under D9 in 17999 (every sentence here is the signed copy).

Every trade is made up. The stored readings are laid out by hand below, and every expected figure
is worked from that layout, never read back from the page's own code (non-negotiable 16):

    trade   direction   before move        after (+30) move
    0..27   even +1, odd -1   with him (28)    0..20 with him (21)
    28..35  as above           against (8)     21..38 against (18)
    36..39  as above           flat (4)        39..42 flat (4)
    40, 41  as above           no bar before   (still counted after)
    42      as above           no bar two before
    43..    as above           no price series, in neither count

    before: 28 agree out of 40 measured -> 28 * 100 / 40 = 70 of 100
    after:  21 agree out of 43 measured -> 21 * 100 / 43 = 48.8, said 49 of 100

The shuffle band is checked against the exact answer: the 40 before-trades hold 18 up moves,
18 down moves and 4 flat ones, and 20 of the 40 trades point up. Shuffling who points where, the
agreeing count is x + (18 - y) where x of the 18 up moves meet an up trade and y of the 18 down
moves do, with the flats taking the rest; each (x, y) has weight C(18,x) C(18,y) C(4,z) over
C(40,20). The test works that out with ``math.comb`` and holds the page's band to it, give or
take the 2,000 draws' sampling.
"""

from __future__ import annotations

import html
import importlib
import json
import math
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from services.production.api import scope_map as S
from services.production.db import models as m
from services.production.db.session import make_engine, make_session, run_migrations
from services.production.mirror import loader
from tests.helpers import worlds

IST = timezone(timedelta(hours=5, minutes=30))

# D9's words, drafted in 17997, signed in 17999. {…} are figures.
TITLE = "The minute before you bought"
BEFORE = (
    "In the last full minute before you bought, the market had already moved your way on "
    "70 of 100 trades."
)
AFTER = (
    "In the 30 minutes from the end of the minute you bought, it moved your way on "
    "49 of 100 trades."
)
FLATS = (
    "A minute that didn't move counts as neither with you nor against you, but it is "
    "still one of the trades."
)
# Re-signed by rikk on 18040 (D9), replacing 17999's line that used the never-use word.
NO_EDGE = (
    "Someone who buys the way the last minute moved, with no skill behind it, would show "
    "this same picture."
)
CHANCE = "Can't be told apart from chance."
NO_PRICES_TAG = "No price series for your dates"
NO_PRICES_LINE = (
    "We don't hold minute prices for the market and days of these trades, so this "
    "isn't counted. It isn't hidden: it can't be measured yet."
)
CARD = "Moving your way the minute before you bought: 70 of 100 trades."

NO_BAR_1 = "no bar for the minute before entry"
NO_BAR_2 = "no bar for the minute two before entry"
NO_SERIES = "no price series for this market"


def need(module: str, name: str | None = None):
    """The new code, as an assertion: a RED test fails on this line, not on an import."""
    try:
        mod = importlib.import_module(module)
    except ImportError:
        mod = None
    assert mod is not None, f"{module} does not exist yet"
    if name is None:
        return mod
    assert hasattr(mod, name), f"{module}.{name} does not exist yet"
    return getattr(mod, name)


BLOCKS = re.compile(
    r"</?(?:p|div|li|ul|ol|section|article|h[1-6]|br|figure|figcaption|table|tr|td|th|"
    r"thead|tbody|header|footer|nav|main|aside|form|button|label|summary|details)\b[^>]*>",
    re.IGNORECASE,
)


def readable(page: str) -> str:
    """The page as a person reads it: a block ends a line, an inline tag (a link round a figure,
    a span round a number) does not add a space, so "70 of 100 trades." reads as written."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", BLOCKS.sub(" ", page))).split())


def sign_of(i: int, kind: str) -> int:
    """The market's move for trade i: with him, against him or flat. Even trades point up."""
    d = 1 if i % 2 == 0 else -1
    return {"with": d, "against": -d, "flat": 0}[kind]


def reading(i: int, before, after) -> dict:
    """One trade's stored reading. ``before``/``after`` are 'with', 'against', 'flat' or a reason."""
    d = 1 if i % 2 == 0 else -1

    def one(kind):
        return sign_of(i, kind) if kind in ("with", "against", "flat") else kind

    if before == "no series":
        return {"v": 1, "d": d, "x": "no series for the underlying"}
    return {"v": 1, "d": d, "x": None, "b": one(before), "a": {"30": one(after)}}


def layout() -> dict[int, dict]:
    rows = {}
    for i in range(28):
        rows[i] = ("with", "with" if i < 21 else "against")
    for i in range(28, 36):
        rows[i] = ("against", "against")
    for i in range(36, 40):
        rows[i] = ("flat", "against" if i < 39 else "flat")
    rows[40] = (NO_BAR_1, "flat")
    rows[41] = (NO_BAR_1, "flat")
    rows[42] = (NO_BAR_2, "flat")
    return rows


def lay_out() -> dict[int, dict]:
    """The whole table above as stored readings."""
    return {i: reading(i, b, a) for i, (b, a) in layout().items()}


def store(client, readings: dict[int, dict] | None, *, rest: str = "no series") -> list[str]:
    """Write readings onto the demo's trades in order; every trade beyond them gets ``rest``
    (a reading with no price series), or no reading at all when ``rest`` is None."""
    ids = []
    with make_session(client.engine) as sess:
        trader = sess.query(m.Trader).filter_by(login_id=client.login).one()
        trips, imp = loader.load_for(sess, trader)
        for i, t in enumerate(trips):
            ids.append(t.trip_id)
            if readings is not None and i in readings:
                body = readings[i]
            elif rest is None:
                continue
            else:
                body = reading(i, "no series", None)
            sess.add(
                m.BarTradeFigure(
                    import_id=imp.id,
                    trip_id=t.trip_id,
                    underlying="NIFTY",
                    reason=None,
                    path=None,
                    short=False,
                    prior_minute=json.dumps(body),
                )
            )
        sess.commit()
    return ids


@pytest.fixture()
def client():
    engine = make_engine(os.environ["SCOPE_DB"])
    run_migrations(engine)
    c = worlds.client_of(worlds.demo(), engine)
    c.engine, c.login = engine, worlds.LOGIN_ID
    return c


def page(client, path="/mirror/fact/before") -> str:
    r = client.get(path)
    assert r.status_code == 200, (path, r.status_code)
    return r.text


# ---------- gate 1: a card on its chapter, a page, the trades behind it, one entry in the map ----------


def test_the_map_has_the_fact_in_chapter_two_just_before_after_you_clicked():
    keys = [f.key for f in S.CHAPTERS[1].facts]
    # Changed by hand: How long you held and Your strikes and expiries now sit between the clock
    # and this fact.
    assert keys == ["math", "run", "clock", "held", "strikes", "before", "after"]
    fact = S.FACTS["before"]
    assert fact.title == TITLE and fact.on_phone_dial is False


def test_the_factor_map_and_findings_know_the_page():
    findings = need("services.production.api.findings")
    assert "before" in findings.LABELS, "findings has no row for the page yet"
    assert (
        findings.LABELS["before"].known.value == "AT_CLICK"
    )  # known at the click: the minute before
    assert findings.LABELS["before"].rung.value == "SEEN"
    from services.production.api import factor_map as FM

    row = next(f for f in FM.FACTORS if f.name == "The minute before you bought")
    assert "before" in row.facts


def test_the_card_on_chapter_two_says_the_figure(client):
    store(client, lay_out())
    text = readable(page(client, "/mirror/chapter/2"))
    assert CARD in text


def test_the_page_opens_to_every_trade_it_counts_never_a_sample(client):
    ids = store(client, lay_out())
    body = page(client)
    # 40 measured before, 43 after: the trades behind it are the 43 measured in either count.
    behind = S.trades_behind("before", _context(client))
    assert len(behind) == 43
    assert {t.trip_id for t in behind} == set(ids[:43])
    assert "See all trades" in body  # 43 is past the 30 a page lists inline (INLINE_TRADES)
    listing = client.get("/mirror/fact/before/trades")
    assert listing.status_code == 200
    assert re.search(r"\b43 trades\.", readable(listing.text)), readable(listing.text)[:400]


def _context(client):
    from services.production.api import after_clicked as AC
    from services.production.api import scope_facts as SF

    with make_session(client.engine) as sess:
        trader = sess.query(m.Trader).filter_by(login_id=client.login).one()
        trips, imp = loader.load_for(sess, trader)
        ctx = SF.record_context(trips)
        ctx["bars"] = AC.load(sess, imp)
        return ctx


# ---------- gates 2 and 3: the figures, with their nouns, in D9's sentences ----------


def test_the_two_sentences_state_the_figures_with_their_noun_and_the_horizon(client):
    store(client, lay_out())
    text = readable(page(client))
    assert TITLE in text
    assert BEFORE in text
    assert AFTER in text
    assert "28 of 40 trades measured." in text and "21 of 43 trades measured." in text


def test_each_figure_opens_the_trades_behind_it_and_has_a_noun(client):
    store(client, lay_out())
    body = page(client)
    links = re.findall(r'<a class="figure-link"[^>]*aria-label="([^"]*)"', body)
    assert any(label.startswith("70 of 100 trades") for label in links), links
    assert any(label.startswith("49 of 100 trades") for label in links), links


def test_a_flat_minute_is_in_the_total_and_the_page_says_so(client):
    store(client, lay_out())
    text = readable(page(client))
    assert FLATS in text
    # 4 flat minutes are among the 40: 28 + 8 + 4. The share is out of all 40, not out of 36.
    assert "28 of 40 trades measured." in text and "28 of 36" not in text


def test_the_no_edge_line_is_on_the_page_once(client):
    store(client, lay_out())
    assert readable(page(client)).count(NO_EDGE) == 1


# ---------- gate 4: the shuffle band beside the figure, from the exact answer ----------


def exact_band(
    n_up_moves: int, n_down_moves: int, n_flat: int, n_up_trades: int
) -> tuple[int, int]:
    """The 2.5th and 97.5th percentile of the agreeing count when who points where is shuffled."""
    pmf: dict[int, int] = {}
    for x in range(n_up_moves + 1):
        for y in range(n_down_moves + 1):
            z = n_up_trades - x - y
            if 0 <= z <= n_flat:
                k = x + (n_down_moves - y)
                pmf[k] = pmf.get(k, 0) + math.comb(n_up_moves, x) * math.comb(
                    n_down_moves, y
                ) * math.comb(n_flat, z)
    total, run, lo, hi = sum(pmf.values()), 0, None, None
    for k in sorted(pmf):
        run += pmf[k]
        if lo is None and run / total >= 0.025:
            lo = k
        if hi is None and run / total >= 0.975:
            hi = k
    return lo, hi


def test_the_band_sits_beside_each_figure_and_matches_the_exact_shuffle(client):
    store(client, lay_out())
    text = readable(page(client))
    bands = re.findall(
        r"Shuffling which way each trade pointed gives (\d+) to (\d+) of 100\.", text
    )
    assert len(bands) == 2, text
    lo, hi = exact_band(18, 18, 4, 20)
    low, high = (int(v) for v in bands[0])
    # of 100 -> counts of 40; the page's 2,000 draws agree with the exact answer to about a trade
    assert abs(low * 40 / 100 - lo) <= 2 and abs(high * 40 / 100 - hi) <= 2, (bands[0], lo, hi)
    assert low <= 70 and high < 70  # 28 of 40 sits above it


def test_a_figure_above_its_band_has_no_chance_line_and_one_inside_has_it(client):
    store(client, lay_out())
    text = readable(page(client))
    # before: 28 of 40, above the band. after: 21 of 43 (49 of 100), inside it.
    assert text.count(CHANCE) == 1
    before_part = text.split(BEFORE)[1].split(AFTER)[0]
    after_part = text.split(AFTER)[1]
    assert CHANCE not in before_part
    assert CHANCE in after_part


# ---------- gate 5, as ruled in 17996 Q3 a: inside the band, the figure shows with its line ----------


def test_a_before_figure_inside_its_band_still_shows_with_the_chance_line(client):
    rows = {}
    for i in range(40):  # 20 with him, 16 against, 4 flat: 50 of 100, inside any shuffle band
        kind = "with" if i < 20 else "against" if i < 36 else "flat"
        rows[i] = reading(i, kind, kind)
    store(client, rows)
    text = readable(page(client))
    before_part = text.split("In the last full minute")[1].split("In the 30 minutes")[0]
    assert "on 50 of 100 trades." in before_part
    assert CHANCE in before_part


# ---------- gate 6 and Q3 c: no series, or dates not covered, is its own state ----------


def test_with_no_price_series_the_page_shows_its_own_state_not_the_figure(client):
    store(client, {i: reading(i, "no series", None) for i in range(5)})
    body = page(client)
    text = readable(body)
    assert NO_PRICES_TAG in text and NO_PRICES_LINE in text
    assert "result-state__figure" in body and "—" in text
    assert "of 100 trades" not in text  # no figure is filled in
    assert NO_EDGE not in text  # nothing to caveat


def test_a_series_that_does_not_cover_his_dates_is_the_same_state(client):
    rows = {i: {"v": 1, "d": 1, "x": "the series does not cover the date"} for i in range(300)}
    store(client, rows)
    text = readable(page(client))
    assert NO_PRICES_TAG in text and NO_PRICES_LINE in text


def test_the_chapter_card_shows_the_state_as_a_dash_never_hidden(client):
    store(client, {i: reading(i, "no series", None) for i in range(5)})
    chapter = readable(page(client, "/mirror/chapter/2"))
    assert TITLE in chapter and NO_PRICES_TAG in chapter


def test_under_30_measured_trades_is_the_not_enough_state(client):
    rows = {i: reading(i, "with" if i % 3 else "against", "flat") for i in range(29)}
    store(client, rows)
    text = readable(page(client))
    assert "Not enough trades yet" in text
    assert "of 100 trades" not in text


def test_a_trade_with_no_reading_yet_is_counted_as_not_worked_out_never_dropped(client):
    store(client, lay_out(), rest=None)
    text = readable(page(client))
    n = len(_context(client)["trips"])
    assert f"Not measured: {n - 40} trades." in text.replace(",", "")
    assert "its figures aren't worked out yet" in text


# ---------- the reasons list ----------


def test_not_measured_names_both_no_bar_reasons_and_the_rest(client):
    store(client, lay_out())
    n = len(_context(client)["trips"])
    text = readable(page(client))
    assert f"Not measured: {n - 40} trades." in text.replace(",", "")
    assert f"{NO_BAR_1} (2)" in text and f"{NO_BAR_2} (1)" in text
    assert f"{NO_SERIES} ({n - 43})" in text.replace(",", "")


def test_every_reason_reads_as_d9_signed_it():
    """17997's reasons list (signed in 17999), as literal text: the six words a trader can meet
    under "Not measured". Two come from 891's module unchanged; the rest are the draft's."""
    words = need("services.production.api.before_clicked", "WORDS")
    reason = need("services.production.mirror.prior_minute", "Reason")
    signed = {
        reason.NO_PRIOR_BAR: "no bar for the minute before entry",
        reason.NO_BAR_TWO_BEFORE: "no bar for the minute two before entry",
        reason.NO_SERIES: "no price series for this market",
        reason.NOT_COVERED: "these days aren't covered",
        reason.NO_ENTRY_BAR: "no bar at entry",
        reason.NO_HORIZON_BAR: "no bar 30 minutes on",
    }
    for r, text in signed.items():
        assert words[r] == text, r


# ---------- the hard constraint: describes, never explains ----------

REFUSED = (
    "you are chasing",
    "you buy too late",
    "your entries are the problem",
    "chasing",
    "too late",
    "saving",
    "saved",
    "avoided",
    "cost you",
    "should",
    "mistake",
    "bad habit",
    "fix",
    "stop buying",
    "wait for",
    "₹",
    "rupee",
    "score",
    "grade",
)


def test_the_page_names_no_cause_scores_nothing_prices_no_habit_and_recommends_nothing(client):
    """The page's own words: from its heading to the trades behind it. Other facts' answers in
    the "All pages" panel (a result in rupees, say) are theirs, not this page's."""
    store(client, lay_out())
    body = page(client)
    own = body[body.index('class="fact__head"') : body.index('id="evidence-title"')]
    # The shared "no charges column, every rupee figure below is gross" line is the layout's, on
    # every fact page of a file without a charges column; it is not this page's wording.
    own = re.sub(r'<p class="gross-line">.*?</p>', "", own, flags=re.DOTALL)
    text = readable(own).lower()
    assert "70 of 100 trades" in text  # the slice is the page's own, not empty
    for phrase in REFUSED:
        assert phrase not in text, phrase
    html = page(client, "/mirror/chapter/2")
    card = re.search(
        r'<a class="story-card[^"]*" href="/mirror/fact/before[?"].*?</a>', html, flags=re.DOTALL
    )
    card = readable(card.group(0)).lower()
    assert "70 of 100 trades" in card
    assert "chasing" not in card and "₹" not in card


def test_the_page_describes_the_move_close_to_close_not_as_the_minutes_own_move(client):
    store(client, lay_out())
    text = readable(page(client))
    assert "In the last full minute before you bought" in text
    assert "the minute's own" not in text and "own move" not in text


# ---------- the band is converted for display without touching |inside ----------


def test_the_inside_filter_other_pages_use_is_unchanged_and_the_shuffle_has_its_own():
    chance = need("services.production.api.chance")
    from services.shared.conditions.leave_out import ChanceBand

    # 919's rule, untouched: a set the size of its pool was compared with nothing.
    assert chance.inside(ChanceBand(5.0, (4.0, 6.0), 10, 10)) is False
    assert chance.inside(ChanceBand(5.0, (4.0, 6.0), 4, 10)) is True
    assert chance.inside(None) is False
    with pytest.raises(chance.NoComparison):
        chance.inside(object())
    pm = need("services.production.mirror.prior_minute")
    shuffle = need("services.production.api.chance", "inside_shuffle")
    assert shuffle(pm.Count(18, 40, (13, 23))) is True
    assert shuffle(pm.Count(28, 40, (13, 23))) is False
    assert (
        shuffle(pm.Count(20, 40, (20, 20))) is False
    )  # one band value: compared with nothing (919)
    assert shuffle(pm.Count(0, 0, None)) is False
    with pytest.raises(chance.NoComparison):
        shuffle(ChanceBand(5.0, (4.0, 6.0), 4, 10))


# ---------- the job stores each trade's reading; 891's count over the stored readings is its count ----------

DAY = date(2026, 3, 2)


def _prices(tmp_path):
    """NIFTY, one made-up Monday: flat at 22000 except the bars set by hand below."""
    from tests.helpers.bar_days import NIFTY_MON, P, day_rows, seed

    seed(tmp_path, "NIFTY", {DAY: day_rows(DAY, time(9, 15), time(15, 30), P, NIFTY_MON)})
    from services.production.prices import layer as L

    return L.Prices(data_dir=tmp_path)


def _leg(**kw):
    from tests.helpers.bar_days import leg

    return leg(**kw)


def _at(hh, mm, ss=0):
    return datetime(2026, 3, 2, hh, mm, ss, tzinfo=IST)


def test_the_job_stores_the_prior_minute_reading_worked_by_hand(tmp_path):
    """NIFTY closes 22000 every minute except 9:40, which closes 22021 (the bars in
    tests/helpers/bar_days.NIFTY_MON), and 10:10, which closes 21990.

    A bought call entered at 9:41:30: the entry minute is 9:41. The prior minute reads close(9:40)
    less close(9:39) = 22021 - 22000 = +21: up, and a bought call needs the market up, so the
    reading is +1 and he is with it. +30 minutes is 10:11, closing 22000, against 9:41's 22000: flat.
    A bought put entered at 10:11:00: close(10:10) - close(10:09) = 21990 - 22000 = -10: down; a
    bought put needs it down, so the market's sign is -1 and the trade's direction is -1.
    A trade entered at 9:15:30 has no 9:14 bar: no bar for the minute before entry."""
    BF = need("services.production.market.bar_figures")
    assert hasattr(BF, "prior_minute_json"), "bar_figures.prior_minute_json does not exist yet"
    prices = _prices(tmp_path)

    def read(trip_id, **kw):
        pos = BF.Position(trip_id=trip_id, legs=(_leg(**kw),))
        return json.loads(BF.prior_minute_json(pos, BF.measure(pos, prices), prices))

    call = read("c", entry=_at(9, 41, 30), exit_=_at(9, 50))
    assert (call["d"], call["x"], call["b"], call["a"]["30"]) == (1, None, 1, 0)
    put = read("p", option_type="PE", entry=_at(10, 11), exit_=_at(10, 20))
    assert (put["d"], put["b"]) == (-1, -1)
    first = read("f", entry=_at(9, 15, 30), exit_=_at(9, 30))
    assert first["b"] == "no bar for the minute before entry"
    unmapped = read("u", symbol="NOSUCH", entry=_at(9, 41, 30), exit_=_at(9, 50))
    assert unmapped["x"] == "no series for the underlying"


def _crude_prices(tmp_path):
    """CRUDEOIL, one made-up Tuesday, 10 Mar 2026: flat at 5000 all day."""
    from tests.helpers.bar_days import day_rows, seed

    day = date(2026, 3, 10)
    seed(tmp_path, "CRUDEOIL", {day: day_rows(day, time(9, 0), time(23, 30), 5000)})
    from services.production.prices import layer as L

    return L.Prices(data_dir=tmp_path)


def test_the_job_stores_the_move_in_points_as_p_the_page_may_read(tmp_path):
    """TICKET-899: through ``bar_figures.prior_minute_json`` on real Positions, "p" is the prior
    minute's move in points, to two places, the market's own (not the trade's direction):

        call at 9:41:30:  close(9:40) 22021 - close(9:39) 22000 = +21   -> "21.00"
        put  at 10:11:00: close(10:10) 21990 - close(10:09) 22000 = -10  -> "-10.00"
        call at 9:30:05:  close(9:29) 22000 - close(9:28) 22000 = 0      -> "0.00"

    and it is the very number ``prior_minute_move`` gives."""
    BF = need("services.production.market.bar_figures")
    pm = need("services.production.mirror.prior_minute")
    prices = _prices(tmp_path)

    def stored(trip_id, **kw):
        pos = BF.Position(trip_id=trip_id, legs=(_leg(**kw),))
        got = json.loads(BF.prior_minute_json(pos, BF.measure(pos, prices), prices))
        moved = pm.prior_minute_move(
            pm.Entry(
                trip_id, "NIFTY", pos.entry_ts, BF.direction(pos) or None, BF.contract_months(pos)
            ),
            prices.for_count(["NIFTY"]),
        )
        return got, moved

    for trip_id, kw, want in (
        ("up", {"entry": _at(9, 41, 30), "exit_": _at(9, 50)}, "21.00"),
        ("down", {"option_type": "PE", "entry": _at(10, 11), "exit_": _at(10, 20)}, "-10.00"),
        ("flat", {"entry": _at(9, 30, 5), "exit_": _at(9, 45)}, "0.00"),
    ):
        got, moved = stored(trip_id, **kw)
        assert got.get("p") == want, trip_id
        assert got["p"] == f"{moved.points:.2f}", trip_id
        assert got["v"] == 1


def test_the_job_stores_no_p_for_a_trade_with_no_sign_or_left_out_or_off_month(tmp_path):
    """TICKET-899: no "p" when the prior bar is missing (the first minute of the day), when the
    trade has no series, and for a crude option on next month's contract (the month branch keeps
    its {"m": ...} row). A crude option on the near month stores its flat minute as "0.00"."""
    BF = need("services.production.market.bar_figures")
    prices = _prices(tmp_path / "n")
    crude = _crude_prices(tmp_path / "c")

    def stored(book, trip_id, **kw):
        pos = BF.Position(trip_id=trip_id, legs=(_leg(**kw),))
        return json.loads(BF.prior_minute_json(pos, BF.measure(pos, book), book))

    first_minute = stored(prices, "f", entry=_at(9, 15, 30), exit_=_at(9, 30))
    assert first_minute["b"] == "no bar for the minute before entry"
    assert "p" not in first_minute
    unmapped = stored(prices, "u", symbol="NOSUCH", entry=_at(9, 41, 30), exit_=_at(9, 50))
    assert unmapped["x"] == "no series for the underlying"
    assert "p" not in unmapped
    ten = datetime(2026, 3, 10, 10, 0, tzinfo=IST)
    out = datetime(2026, 3, 10, 10, 20, tzinfo=IST)
    april = stored(
        crude,
        "a",
        symbol="CRUDEOIL",
        exchange="MCX",
        strike=Decimal(5000),
        quantity=100,
        expiry=date(2026, 4, 16),
        entry=ten,
        exit_=out,
    )
    assert april.get("m") and "p" not in april and "b" not in april
    march = stored(
        crude,
        "m",
        symbol="CRUDEOIL",
        exchange="MCX",
        strike=Decimal(5000),
        quantity=100,
        expiry=date(2026, 3, 16),
        entry=ten,
        exit_=out,
    )
    assert march["b"] == 0 and march.get("p") == "0.00"


def test_a_readings_signs_counted_by_891_give_891s_own_count(tmp_path):
    """The page counts what the job stored. Counted by 891's ``tally``, the stored readings of
    these trades give the same figures as ``prior_minute.count`` over the same bars."""
    BF = need("services.production.market.bar_figures")
    pm = need("services.production.mirror.prior_minute")
    assert hasattr(pm, "tally") and hasattr(pm, "read_trip"), (
        "prior_minute.tally does not exist yet"
    )
    prices = _prices(tmp_path)
    legs = [
        ("a", {"entry": _at(9, 41, 30), "exit_": _at(9, 50)}),
        ("b", {"option_type": "PE", "entry": _at(10, 11), "exit_": _at(10, 20)}),
        ("c", {"entry": _at(9, 30, 5), "exit_": _at(9, 45)}),
        ("d", {"entry": _at(9, 15, 30), "exit_": _at(9, 30)}),
    ]
    positions = [BF.Position(trip_id=t, legs=(_leg(**kw),)) for t, kw in legs]
    entries = [pm.Entry(p.trip_id, "NIFTY", p.entry_ts, BF.direction(p) or None) for p in positions]
    series = prices.for_count(["NIFTY"])
    want = pm.count(entries, series)
    reads = []
    for p in positions:
        stored = json.loads(BF.prior_minute_json(p, BF.measure(p, prices), prices))
        reads.append(BF.read_of(p.trip_id, stored))
    got = pm.tally(reads)
    assert (got.before.agreed, got.before.measured, got.before.band) == (
        want.before.agreed,
        want.before.measured,
        want.before.band,
    )
    assert (got.after[30].agreed, got.after[30].measured, got.after[30].band) == (
        want.after[30].agreed,
        want.after[30].measured,
        want.after[30].band,
    )
    assert got.unmeasured_by_reason() == want.unmeasured_by_reason()


def test_a_naive_entry_time_is_refused_not_given_the_machines_zone(tmp_path):
    """17136 §3: prior_minute raises for a naive timestamp, on purpose. The stored reading must
    not paper over it by attaching a zone."""
    pm = need("services.production.mirror.prior_minute")
    assert hasattr(pm, "read_trip"), "prior_minute.read_trip does not exist yet"
    naive = pm.Entry("n", "NIFTY", datetime(2026, 3, 2, 9, 41, tzinfo=None), 1)  # noqa: DTZ001
    with pytest.raises(ValueError):
        pm.read_trip(naive, _prices(tmp_path).for_count(["NIFTY"]))


def test_the_page_works_out_no_bar_and_opens_no_series_file():
    """Pages read stored readings only (999): the page's module imports no price layer."""
    mod = need("services.production.api.before_clicked")
    source = Path(mod.__file__).read_text(encoding="utf-8")
    assert (
        "prices import layer" not in source and "day_store" not in source and ".bar(" not in source
    )


# ---------- negative space ----------


def test_a_state_page_carries_no_other_surfaces_words_and_no_exception_text(client):
    store(client, {i: reading(i, "no series", None) for i in range(5)}, rest=None)
    body = page(client)
    for leak in ("Traceback", "Reason.", "NO_SERIES", "ValueError", "None", "{{", "&lt;"):
        assert leak not in body, leak
