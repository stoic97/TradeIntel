"""TICKET-1364: the new Home, part 3 - Your process, What's working, Net P&L by day of week,
Your focus and What Scope found, ported from the local prototype proto/home-story (1e578dd1).

Every record here is made up for the test. The words are typed from the signed D9 list (the
founder's comment 18926 on 1362), never read back from the templates or the modules.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from services.production.api import heroes as H
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api import year_view as YV
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.rules import chips
from services.shared.schemas import scope_v1 as s_enums

ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = ROOT / "services/production/api/templates/home"
IST = ZoneInfo("Asia/Kolkata")

# --- the signed words (comment 18926 on 1362, the 1364 part), typed here ------------------
SIGNED = (
    "Your process",
    "Your process ›",
    "After a win or loss",
    "First 30 minutes",
    "Size",
    "Risk",
    "Consistency",
    "After a loss",
    "After a win",
    "The rest",
    "Usual N lot",
    "N lots or more",
    "Best N wins",
    "Worst N trades",
    "Months that made money",
    "Months that lost",
    "₹X a trade",
    "N trades",
    "What's working",
    "All of Scope ›",
    "Book",
    "Your 3 best days in the last 30 had N–M trades each.",
    "Your last 5 sessions: N stayed at your usual N lot.",
    "Your best trade in the last 30: <instrument>, held N min",
    "First week that made money since the week of <date>.",
    "You haven't traded on a <Weekday> since <date>.",
    "Net P&L by day of week",
    "By hour ›",
    "Tap any bar to see those trades",
    "₹0",
    "worst",
    "<Weekday>: special session",
    "<Weekday>: fewer than N trades",
    "Your focus",
    "Pick one thing from your process and what's working, above. Scope checks it in every file "
    "you upload.",
    "Make this my focus",
    "Your edge",
    "Size",
    "Stay at N lot(s)",
    "N trades a day made ₹X",
    "Usual N lot made money X; N lots or more, Y",
    "Your focus: <rule>",
    "kept / broken / no trades",
    "Kept on x of y trading days in the last 4 weeks · after the line: N trades · ₹X",
    "Checked from your file of <date>. Next file, next check.",
    "Change focus ›",
    "Your rules ›",
    "Scope found N things in your trades",
    "M of N opened",
    "Seen in N of your trades",
    "Open ›",
    "Scope hasn't seen your trades since <date>, about N months.",
    "See if <Weekday> is still your worst day",
    "Your <year> in review ›",
    # from 1362's part of the same list, used here as signed there
    "Open Scope",
    "Upload new trades",
    "Why? ›",
)
QUESTIONS = (
    "What did you do after two straight losses?",
    "How soon did you trade again after closing?",
    "What did the market do in the minute before you bought?",
    "What did you do the day after a big day?",
    "Did your size change after a losing trade?",
    "What did the price do after your entry?",
    "What did the price do after you closed?",
    "When did you trade the same direction again?",
    "What happened on the day you made the most trades?",
    "How long did you hold your trades?",
    "Which strikes and expiries did you pick?",
    "What don't your broker's statements show?",
    "What happened on your five worst days?",
    "What happened on your five best days?",
    "What happened in your longest losing run?",
    "Which trades made and lost you the most?",
    "How much did charges take from each trade?",
    "How often did you win, and by how much?",
    "Which hours went best and worst for you?",
)


def _mod(name: str):
    """The module under test; on main it does not exist yet, which is an assertion, not a crash."""
    full = f"services.production.api.{name}"
    assert importlib.util.find_spec(full) is not None, f"{full} is not built yet"
    return importlib.import_module(full)


def words(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def section(html: str, cls: str) -> str:
    """The element whose class list starts with ``cls``, to its closing tag."""
    found = re.search(rf'<section class="(?:card )?(?:hm-sec )?{cls}\b.*?</section>', html, re.S)
    assert found is not None, f"no {cls} section on the page"
    return found.group(0)


# --- a made-up record, written over the fixture trader's import ------------------------------


def _trader(sess):
    return sess.scalars(select(m.Trader).where(m.Trader.login_id == "fx")).one()


def made_up(engine, rows: list[tuple[str, str, int, int, int]]) -> None:
    """Replace the signed-in trader's trades with ``rows``: (day, HH:MM opened, minutes held,
    net in rupees, lots). One option on WIDGETOIL (lot of 100), MCX, opening 09:00."""
    with make_session(engine) as sess:
        trader = _trader(sess)
        imp = sess.scalars(select(m.Import).where(m.Import.trader_id == trader.id)).one()
        sess.execute(delete(m.Trip).where(m.Trip.import_id == imp.id))
        for i, (day, hhmm, held, net, lots) in enumerate(rows):
            entry = datetime.fromisoformat(f"{day}T{hhmm}:00").replace(tzinfo=IST)
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=f"m{i:05d}",
                    trading_day=day,
                    exchange="MCX",
                    symbol="WIDGETOIL",
                    segment="OPT",
                    direction="LONG",
                    entry_ts=entry,
                    exit_ts=entry + timedelta(minutes=held),
                    quantity=100 * lots,
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(net),
                    fees=Decimal(0),
                    net=Decimal(net),
                    fees_available=False,
                    risk_unit_source=s_enums.RiskUnitSourceV1("declared_budget"),
                )
            )
        sess.commit()


def weekdays_from(start: str, n: int) -> list[str]:
    d, out = date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


DAYS = weekdays_from("2026-09-01", 25)

# Totals and per trade point opposite ways (gate 1), worked by hand:
#   first 30 minutes (09:10): 25 days x 1 trade x +1,000 = +25,000 over 25 trades = +1,000 a trade
#   the rest (11:00):         25 days x 3 trades x +400  = +30,000 over 75 trades = +400 a trade
# By total the rest is ahead (30,000 > 25,000); a trade at a time the first 30 minutes is.
OPPOSITE = [(d, "09:10", 20, 1000, 1) for d in DAYS] + [
    (d, "11:00", 10, 400, 1) for d in DAYS for _ in range(3)
]


def _trips(engine):
    with make_session(engine) as sess:
        return loader.load_for(sess, _trader(sess))


# ---------- gate 1: like for like, per trade where the groups differ in size ----------


def test_a_habit_is_ordered_per_trade_where_totals_point_the_other_way():
    HH = _mod("home_habits")
    # After a loss: 30 trades, +6,000 (+200 a trade). After a win: 5 trades, +3,000 (+600 a trade).
    sides = (
        H.Side("After a loss", Decimal(6000), 30, "/a", True),
        H.Side("After a win", Decimal(3000), 5, "/b", True),
    )
    row = HH.habits([("After a win or loss", sides, "/why")], [], {})[0]
    assert (row["better"]["label"], row["better"]["value"], row["better"]["trades"]) == (
        "After a win",
        Decimal(600),
        5,
    )
    assert (row["worse"]["label"], row["worse"]["value"], row["worse"]["trades"]) == (
        "After a loss",
        Decimal(200),
        30,
    )
    assert row["kind"] == "per_trade" and row["href"] == "/why"


def test_on_a_made_up_record_home_says_first_30_minutes_a_trade_not_in_totals(client, engine):
    made_up(engine, OPPOSITE)
    html = client.get("/").text
    proc = section(html, "hm-hab")
    row = re.search(r'<li class="hm-hab__row" data-habit="First 30 minutes">.*?</li>', proc, re.S)
    assert row is not None
    said = words(row.group(0))
    assert said.startswith(
        "First 30 minutes First 30 minutes +₹1,000 a trade 25 trades The rest "
        "+₹400 a trade 75 trades"
    ), said
    assert "+₹25,000" not in said and "+₹30,000" not in said
    assert 'href="/scope/hero/clock#hero-first-30"' in row.group(0)
    # each side opens its trades: the count it says is the count its list holds
    hrefs = re.findall(r'<a class="hm-hab__side[^"]*" href="([^"]+)"', row.group(0))
    counts = [
        len(re.findall(r'<article class="trade">', client.get(unescape(h)).text)) for h in hrefs
    ]
    assert counts == [25, 75]


def test_per_trade_sides_round_half_up_and_put_the_worse_first():
    """The shape and rounding of the hero screens' helper (1369), the one Home's Your process
    reads: PerTrade entries, worse per trade first, per trade = total / trades rounded half up
    to the rupee."""
    sides = (
        H.Side("10:00", Decimal("-13250"), 21, None, True, each=True),
        H.Side("09:00", Decimal("-6850"), 14, None, True, each=True),
    )
    got = H.per_trade_sides(sides)
    # -13,250 / 21 = -630.95 -> -631; -6,850 / 14 = -489.29 -> -489
    assert [(s.label, s.per_trade, s.trades, s.total) for s in got] == [
        ("10:00", Decimal(-631), 21, Decimal(-13250)),
        ("09:00", Decimal(-489), 14, Decimal(-6850)),
    ]
    # half up: +5 / 2 = 2.5 -> 3; +9 / 2 = 4.5 -> 5
    half = H.per_trade_sides(
        (
            H.Side("a", Decimal(5), 2, None, True, each=True),
            H.Side("b", Decimal(9), 2, None, True, each=True),
        )
    )
    assert [s.per_trade for s in half] == [Decimal(3), Decimal(5)]


def test_homes_per_trade_sides_are_the_clock_heroes_own(client, engine):
    """Home's First 30 minutes row reads ``heroes.per_trade_sides`` on the clock screen's own
    first-30 block: the same labels, per-trade figures, trade counts, worse side and better."""
    HH = _mod("home_habits")
    from services.production.api.routes_mirror import whole_record

    with make_session(engine) as sess:
        trader = _trader(sess)
        trips, imp = loader.load_for(sess, trader)
        ctx = whole_record(sess, trader, trips, imp)
        facts = SF.facts(ctx, imp)
        screen = H.build("clock", H.Record(trips, imp, ctx, loader.expiries_for(sess, imp)))
    block = next(b for b in screen.blocks if b.key == "first-30")
    worse, better = H.per_trade_sides(block.sides)
    pair = [p for p in HH.pairs((trips, imp, ctx), facts) if p[0] == "First 30 minutes"]
    row = HH.habits(pair, trips, SM.trade_nets(trips))[0]
    assert row["name"] == "First 30 minutes"
    for side, hero in ((row["worse"], worse), (row["better"], better)):
        assert (side["label"], side["value"], side["trades"]) == (
            hero.label,
            hero.per_trade,
            hero.trades,
        )


def test_homes_first_30_minutes_says_the_clock_heroes_per_trade_figures(client):
    """1369's gate 2 on the same record (the contract fixture): its first-30 block says
    "-2,000 across 2 trades, -1,000 a trade" and "-23,000 across 38 trades, -605 a trade"
    (pinned in 1369's own test). Home's Your process prints the same two figures:
    -2,000 / 2 = -1,000; -23,000 / 38 = -605.26, to the rupee -605."""
    html = client.get("/").text
    row = re.search(r'<li class="hm-hab__row" data-habit="First 30 minutes">.*?</li>', html, re.S)
    assert row is not None
    said = words(row.group(0))
    assert "The rest −₹605 a trade 38 trades" in said
    assert "First 30 minutes −₹1,000 a trade 2 trades" in said
    # the better side first: -605 a trade is better than -1,000 a trade
    assert said.index("The rest") < said.index("First 30 minutes −₹1,000")


def test_a_losing_better_side_is_red_and_faded_never_green():
    HH = _mod("home_habits")
    sides = (
        H.Side("First 30 minutes", Decimal(-900), 3, None, True),
        H.Side("The rest", Decimal(-2000), 40, None, True),
    )
    row = HH.habits([("First 30 minutes", sides, "/why")], [], {})[0]
    assert row["better"]["label"] == "The rest" and row["better"]["value"] == Decimal(-50)
    assert row["better"]["tone"] == "loss" and row["bar_a"] == "lost"
    css = (ROOT / "services/production/api/static/css/pages/home-habits.css").read_text()
    rule = re.search(r"\.hm-hab__bar--lost \{([^}]*)\}", css).group(1)
    assert "var(--color-loss)" in rule and "opacity" in rule and "gain" not in rule


# ---------- gate 2: What's working never shows a losing row; observations only when true -----


def test_whats_working_has_no_red_row_on_a_record_that_lost(client, engine):
    HH = _mod("home_habits")
    # every trade lost: no money row can show
    made_up(engine, [(d, "11:00", 10, -300, 1) for d in DAYS for _ in range(2)])
    trips, _imp = _trips(engine)
    nets = SM.trade_nets(trips)
    assert HH.working([], None, trips, nets) == []
    html = client.get("/").text
    if 'id="hm-works"' in html:
        works = section(html, "hm-works")
        assert "num--loss" not in works and "−₹" not in words(works)
        assert 'data-working="money"' not in works


def test_whats_working_money_rows_are_findings_and_books_that_made_money():
    HH = _mod("home_habits")
    groups = [
        {
            "key": "after-loss",
            "name": "Decisions",
            "href": "/h1",
            "sides": (
                H.Side("After a loss", Decimal(-500), 4, "/l", True),
                H.Side("After a win", Decimal(700), 4, "/w", True),
            ),
        },
        {
            "key": "clock",
            "name": "Clock",
            "href": "/h2",
            "sides": (
                H.Side("09:00", Decimal(-50), 4, "/c", True),
                H.Side("10:00", Decimal(-10), 4, "/d", True),
            ),
        },
        {
            "key": "behaviour",
            "name": "Behaviour",
            "href": "/h3",
            "sides": (
                H.Side("1–2 trades", Decimal(900), 4, "/e", True),
                H.Side("3 trades or more", Decimal(-900), 4, "/f", True),
            ),
        },
    ]
    rows = HH.working(groups, {"key": "behaviour"}, [], {})
    # the clock's best side lost and the Your edge finding is the chip's own: one row
    assert [(r["group"], r["label"], r["net"]) for r in rows] == [
        ("Decisions", "After a win", Decimal(700))
    ]


def test_each_observation_shows_only_when_it_is_true(engine, client):
    HH = _mod("home_habits")
    made_up(engine, OPPOSITE)
    trips, _ = _trips(engine)
    nets = SM.trade_nets(trips)
    said = {o["key"]: o for o in HH.noticed(trips, nets, None)}
    # every day made +2,200 from 4 trades: the 3 best days had 4 trades each
    assert said["best-days"]["text"] == "Your 3 best days in the last 30 had 4 trades each."
    # every trade is 1 lot: all of his last 5 sessions stayed at it
    assert said["usual-size"]["text"] == "Your last 5 sessions: 5 stayed at your usual 1 lot."
    # the best trade in his last 30 days: +1,000, held 20 minutes
    assert said["best-trade"]["text"] == "Your best trade in the last 30: WIDGETOIL, held 20 min"
    assert said["best-trade"]["figure"] == Decimal(1000)
    # every week made money: no "first week" line; no weekday lost: no "haven't traded" line
    assert "first-week" not in said and "weekday" not in said

    # Week of 07 Sep made money (+1,000 a day), week of 14 Sep lost (-500 a day), week of 21 Sep
    # made money again (+800 a day, +4,000): its first week that made money since 07 Sep. One of
    # his last 5 sessions (24 Sep) was at 2 lots: 4 of 5 stayed at his usual 1 lot.
    rows = [(d, "11:00", 10, 1000, 1) for d in weekdays_from("2026-09-07", 5)]
    rows += [(d, "11:00", 10, -500, 1) for d in weekdays_from("2026-09-14", 5)]
    rows += [
        (d, "11:00", 10, 800, 2 if d == "2026-09-24" else 1) for d in weekdays_from("2026-09-21", 5)
    ]
    made_up(engine, rows)
    trips, _ = _trips(engine)
    nets = SM.trade_nets(trips)
    said = {o["key"]: o for o in HH.noticed(trips, nets, None)}
    assert said["first-week"]["text"] == "First week that made money since the week of 07 Sep 2026."
    assert said["first-week"]["figure"] == Decimal(4000)
    assert said["usual-size"]["text"] == "Your last 5 sessions: 4 stayed at your usual 1 lot."
    assert all(o.get("figure") is None or o["figure"] > 0 for o in said.values())


def test_the_weekday_line_names_the_charts_outlined_day_and_its_last_date(client, engine):
    HH = _mod("home_habits")
    # Mondays lose (-700), every other day makes +300; no Monday after 7 Sep, and his file runs
    # to Fri 25 Sep: 18 days since his last Monday
    rows = [
        (d, "11:00", 10, -700 if date.fromisoformat(d).weekday() == 0 else 300, 1)
        for d in weekdays_from("2026-08-03", 40)
    ]
    rows = [
        r for r in rows if not (date.fromisoformat(r[0]).weekday() == 0 and r[0] > "2026-09-07")
    ]
    made_up(engine, rows)
    trips, _ = _trips(engine)
    nets = SM.trade_nets(trips)
    week = HH.weekdays(trips, nets, {})
    assert week["worst"] == "Monday"
    said = {o["key"]: o for o in HH.noticed(trips, nets, week["worst"])}
    assert said["weekday"]["text"] == "You haven't traded on a Monday since 07 Sep 2026."


# ---------- gate 3: focus options are checkable kinds; focus set reads 1350's card ----------


def test_focus_options_are_only_kinds_rules_can_check(monkeypatch):
    HH = _mod("home_habits")
    win, loss = SimpleNamespace(is_win=True, lots=1), SimpleNamespace(is_win=False, lots=3)
    # usual 1 lot: 30 trades, 24 made money (80 of 100); 3 lots or more: 30 trades, 6 (20 of 100)
    usual = [win] * 24 + [SimpleNamespace(is_win=False, lots=1)] * 6
    big = [loss] * 24 + [SimpleNamespace(is_win=True, lots=3)] * 6
    monkeypatch.setattr(HH, "sizes", lambda trips, rows=None: HH.Sizes(Decimal(1), usual, big))
    card = {
        "key": "behaviour",
        "href": SM.hero_href("behaviour"),
        "sides": (
            H.Side("1–2 trades", Decimal(5000), 40, None, True),
            H.Side("3 trades or more", Decimal(-2000), 30, None, True),
        ),
    }
    opts = HH.focus_options(card, [])
    assert [(o["from"], o["words"], o["kind"]) for o in opts] == [
        ("Your edge", "At most 2 trades in a day", "most_trades"),
        ("Size", "Stay at 1 lot", "most_lots"),
    ]
    assert opts[0]["label"] == "1–2 trades a day" and opts[0]["value"] == Decimal(5000)
    assert (opts[1]["usual_rate"], opts[1]["top"], opts[1]["top_rate"]) == (80, 3, 20)
    assert [o["href"] for o in opts] == [
        "/rules/set?kind=most_trades&value=2&back=/scope/hero/behaviour",
        "/rules/set?kind=most_lots&value=1",
    ]
    for o in opts:
        assert o["kind"] in chips.FACTORS
    # the clock's first 30 minutes has no kind rules/ can check: never offered
    clock = {
        "key": "clock",
        "href": SM.hero_href("clock"),
        "sides": (
            H.Side("First 30 minutes", Decimal(900), 30, None, True),
            H.Side("The rest", Decimal(-900), 30, None, True),
        ),
    }
    assert [o["kind"] for o in HH.focus_options(clock, [])] == ["most_lots"]


def test_the_focus_link_carries_the_kind_and_value_and_set_a_rule_fills_it_in(client):
    """1365's route takes ``kind=`` and ``value=``: the link names both, and the page it opens
    has that kind's chip for the value filled in (the cursor on it). A value that is not one of
    the kind's chips is left off, so the page opens with none filled in."""
    HH = _mod("home_habits")
    assert HH.set_href("most_lots", None, 4) == "/rules/set?kind=most_lots&value=4"
    assert HH.set_href("most_trades", "/scope/hero/behaviour", 2) == (
        "/rules/set?kind=most_trades&value=2&back=/scope/hero/behaviour"
    )
    assert HH.set_href("most_lots", None, 9) == "/rules/set?kind=most_lots"  # not a chip
    filled = re.compile(r'<button[^>]*\bautofocus\b[^>]*name="value" value="(\d+)"')
    for kind, value in (("most_lots", 4), ("most_trades", 2)):
        page = client.get(unescape(HH.set_href(kind, None, value))).text
        main = page.split("<main", 1)[1]
        assert filled.findall(main) == [str(value)], kind
        form = re.search(r"<form[^>]*>(?:(?!</form>).)*\bautofocus\b.*?</form>", main, re.S)
        assert form and f'name="factor" value="{kind}"' in form.group(0), kind
    page = client.get(HH.set_href("most_lots", None, 9)).text
    assert not filled.findall(page.split("<main", 1)[1])


def _rule(engine, factor: str, value: int, applies_from: str, at: datetime) -> None:
    f = chips.FACTORS[factor]
    with make_session(engine) as sess:
        sess.add(
            m.RuleDeclaration(
                trader_id=_trader(sess).id,
                text=f.words(value),
                declared_at=at,
                factor=factor,
                value=value,
                applies_from=applies_from,
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()


def test_with_no_focus_the_card_sits_after_whats_working_and_offers_set_a_rule(
    client, engine, monkeypatch
):
    # Ruled on 1364: the card shows only with an option to pick; one made-up option here.
    HH = _mod("home_habits")
    real = HH.focus_options

    def one_option(card, trips, rows=None):
        return real(card, trips, rows) or [
            {
                "from": "Size",
                "words": "Stay at 1 lot",
                "kind": "most_lots",
                "why": "size",
                "usual": "1 lot",
                "usual_rate": 80,
                "top": 3,
                "top_rate": 20,
                "href": "/rules/set?factor=most_lots",
            }
        ]

    monkeypatch.setattr(HH, "focus_options", one_option)
    made_up(engine, OPPOSITE)
    html = client.get("/").text
    focus = section(html, "hm-focus")
    said = words(focus)
    assert said.startswith(
        "Your focus Your rules › Pick one thing from your process and what's "
        "working, above. Scope checks it in every file you upload."
    )
    assert 'href="/rules"' in focus and 'data-focus="pick"' in focus
    for href in re.findall(r'class="btn btn--secondary hm-fo__btn" href="([^"]+)"', focus):
        # 1397: "Make this my focus" opens the Rules tab's one-tap start with that kind chosen
        kind = re.search(r"^/rules\?focus=(\w+)#rx-hero$", unescape(href)).group(1)
        assert kind in chips.FACTORS
    assert html.index('id="hm-works"') < html.index('id="hm-focus"')


def test_focus_set_is_his_newest_rule_and_its_counts_are_your_rules_own(client, engine):
    made_up(engine, OPPOSITE)  # 4 trades every day: "at most 2" breaks on every day
    start = DAYS[-12]
    _rule(engine, "most_lots", 2, start, datetime(2026, 9, 20, tzinfo=UTC))
    _rule(engine, "most_trades", 2, start, datetime(2026, 9, 21, tzinfo=UTC))  # the newest
    html = client.get("/").text
    focus = section(html, "hm-focus")
    said = words(focus)
    assert said.startswith("Your focus: At most 2 trades in a day Change focus ›"), said
    # Your rules' card for the same rule, printed on /rules: its card comes first, the chips' own
    # order of kinds putting most trades before size. Since 1396 the card says the days he traded
    # and kept it, and the trades that broke a rule are "Does keeping it pay?"'s (size broke none;
    # two rules in force, so 1399's side reads "Broke one").
    rules = words(client.get("/rules").text)
    kept = re.search(r"(\d+) of (\d+) days? you traded, kept", rules)
    breach = re.search(r"Broke one (\d+) trades Total (\S+)", rules)
    assert kept is not None and breach is not None, rules
    n, net = breach.groups()
    # worked by hand: declared 21 Sep 05:30 IST, it governs 21 Sep to 05 Oct, 11 trading days of
    # 4 trades each; the 3rd and 4th (11:00, +400 each) broke it: 22 trades, +8,800
    assert (kept.groups(), (n, net)) == (("0", "11"), ("22", "+₹8,800"))
    assert (
        f"Kept on {kept.group(1)} of {kept.group(2)} trading days in the last 4 weeks · after "
        f"the line: {n} trades · {net}"
    ) in said
    assert "Checked from your file of " in said and "Next file, next check." in said
    # under the Recently row, before Know your numbers and Your process
    assert (
        html.index('class="hn hn-recent"')
        < html.index('id="hm-focus"')
        < html.index('id="hs-numbers"')
        < html.index('id="hm-hab"')
    )
    strip = re.findall(r'class="hm-fw__d hm-fw__d--([\w-]+)" data-day', focus)
    assert len(strip) == 20 and strip.count("broken") == 11


# ---------- gate 4: N and M are real; questions one per chapter, teaser under 60 of 100 ------


def test_n_counts_pages_with_a_finding_and_m_the_ones_he_opened(client, engine):
    """Home's N and M are found_pages' (1367): the fact pages with a finding (worked out in the
    facts index every chapter page reads) and the hero screens whose aha Home would print, and
    the ones of them he opened in this upload."""
    FP = _mod("found_pages")
    from services.production.api.routes_mirror import whole_record

    def seam():
        with make_session(engine) as sess:
            trader = _trader(sess)
            trips, imp = loader.load_for(sess, trader)
            ctx = whole_record(sess, trader, trips, imp)
            facts = SF.facts(ctx, imp)
            record = H.Record(trips, imp, ctx, loader.expiries_for(sess, imp))
            return FP.for_home(sess, trader, record, facts), facts

    found, facts = seam()
    pages = {p.key for p in SM.PAGES}
    fact_pages = {k for k, f in facts.items() if k in pages and not f["state"]}
    assert {p.key for p in found.pages if p.kind == FP.FACT} == fact_pages
    assert any(p.kind == FP.HERO for p in found.pages), "hero screens count too"
    html = client.get("/").text
    head = words(section(html, "hm-found"))
    n = int(re.search(r"Scope found (\d+) things in your trades", head).group(1))
    assert n == found.n > len(fact_pages) > 0
    assert re.search(rf"\b0 of {n} opened", head)
    keys = re.findall(r'class="hm-q" href="[^"]+" data-page="([\w-]+)"', html)
    assert keys, "question cards from unopened pages"
    for key in keys[:2]:
        assert client.get(SM.fact_href(key, lens=False)).status_code == 200
    head = words(section(client.get("/").text, "hm-found"))
    assert re.search(rf"\b2 of {n} opened", head), head
    assert seam()[0].m == 2
    # a hero screen he opens counts in M too, as found_pages counts it
    hero = next(p for p in found.pages if p.kind == FP.HERO)
    assert client.get(hero.href).status_code == 200
    head = words(section(client.get("/").text, "hm-found"))
    assert re.search(rf"\b3 of {n} opened", head), head
    assert seam()[0].m == 3


def test_question_cards_are_one_per_chapter_and_the_teaser_only_under_60_of_100():
    HF = _mod("home_found")
    FP = _mod("found_pages")
    by_chapter: dict[str, list[str]] = {}
    for p in SM.PAGES:
        by_chapter.setdefault(SM.chapter_of(p.key)[0].name, []).append(p.key)
    two = [keys for keys in by_chapter.values() if len(keys) >= 2]
    assert len(two) >= 2
    found = {k for keys in by_chapter.values() for k in keys}
    # 100 trades: a page seen in 59 is a minority, one seen in 60 is not
    facts = {k: {"state": "", "trade_count": 59 if i % 2 else 60} for i, k in enumerate(found)}

    def seen(keys, opened=frozenset()):
        pages = tuple(FP.Page(FP.FACT, k) for k in sorted(keys))
        return FP.Found(pages, frozenset(p for p in pages if p.key in opened))

    cards = HF.questions(facts, seen(found), 100)
    assert len(cards) == 3
    assert len({c["group"] for c in cards}) == 3
    for c in cards:
        assert c["count"] == (59 if facts[c["key"]]["trade_count"] == 59 else None)
    # opened pages never come back as cards
    opened = frozenset(c["key"] for c in cards)
    assert not {c["key"] for c in HF.questions(facts, seen(found, opened), 100)} & opened
    # only one chapter has unopened findings: one card, never a second from the same chapter
    one = set(two[0])
    assert len(HF.questions(facts, seen(one), 100)) == 1


def test_every_question_is_a_signed_one():
    HF = _mod("home_found")
    assert set(HF.ASKED.values()) <= set(QUESTIONS)


def test_the_stale_line_and_the_year_in_review(client, engine, monkeypatch):
    made_up(engine, OPPOSITE)  # last trade closes on 05 Oct 2026; no weekday lost
    monkeypatch.setattr(YV, "today", lambda: date(2027, 1, 5))
    band = words(section(client.get("/").text, "hm-found"))
    # 05 Oct 2026 to 05 Jan 2027: 92 days, 92 / 30.44 = 3.02, about 3 months
    assert "Scope hasn't seen your trades since 05 Oct 2026, about 3 months." in band
    assert "See if" not in band  # no weekday lost: no worst day to name
    assert band.endswith("Your 2026 in review ›")
    monkeypatch.setattr(YV, "today", lambda: date(2026, 10, 20))  # 15 days on, not January
    band = words(section(client.get("/").text, "hm-found"))
    assert "Scope hasn't seen" not in band and "in review" not in band


def test_the_stale_line_names_the_worst_weekday(client, engine, monkeypatch):
    rows = [
        (d, "11:00", 10, -700 if date.fromisoformat(d).weekday() == 0 else 300, 1)
        for d in weekdays_from("2026-08-03", 30)
    ]
    made_up(engine, rows)
    monkeypatch.setattr(YV, "today", lambda: date(2026, 12, 22))
    band = words(section(client.get("/").text, "hm-found"))
    assert "See if Monday is still your worst day" in band


# ---------- gate 5: Guide me lights places that are on Home ----------


def test_guide_mes_rules_step_lights_your_focus_or_the_nav(client):
    # Ruled on 1364: Your focus's "Your rules ›", or the nav's Rules when the card is hidden.
    def rules_step(**shown):
        steps = SM.home_tour(**shown)[0].steps
        return [s.target for s in steps if s.text == "Check your rules: tap Your rules."]

    assert rules_step(focus=True) == ['.hm-focus a[href="/rules"]']
    assert rules_step(focus=False) == ['.bottom-nav a[href="/rules"]']
    html = client.get("/").text
    said = unescape(html)
    if 'id="hm-focus"' in html:
        assert 'href="/rules"' in section(html, "hm-focus")
        assert 'data-tour-step=".hm-focus a[href="/rules"]"' in said
    else:
        assert 'data-tour-step=".bottom-nav a[href="/rules"]"' in said


def test_with_no_focus_and_no_option_there_is_no_focus_card(client, engine, monkeypatch):
    # Ruled on 1364: an empty card with only its intro line adds nothing.
    from services.production.api import home_habits as HH

    real = HH.home_context
    monkeypatch.setattr(HH, "home_context", lambda *a: real(*a) | {"focus": None, "focus_opts": []})
    html = client.get("/").text
    assert 'id="hm-focus"' not in html and "Pick one thing from your process" not in html


# ---------- gate 6: the words are the signed ones ----------


def _fragments(template: str) -> list[str]:
    text = re.sub(r"\{#.*?#\}", " ", template, flags=re.S)
    text = re.sub(r"\{%-?\s*set icons.*?%\}", " ", text, flags=re.S)
    text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", "\x00", text, flags=re.S)
    text = re.sub(r"<[^>]+>", "\x00", text)
    out = []
    for frag in unescape(text).split("\x00"):
        frag = frag.strip(" \n·›✕,;.:()")
        if frag and not re.fullmatch(r"[\W\d]*|[MTWF]", frag):
            out.append(frag)
    return out


def test_every_word_in_the_new_templates_is_on_the_signed_list():
    blob = " | ".join(SIGNED)
    for name in ("_process.html", "_working.html", "_weekday.html", "_focus.html", "_found.html"):
        path = TEMPLATES / name
        assert path.exists(), f"{name} is not built yet"
        for frag in _fragments(path.read_text(encoding="utf-8")):
            if frag in ("month", "months", "lots", "lot"):  # "about N months", "N lot(s)"
                continue
            assert frag in blob, f"{name}: {frag!r} is not on the signed list"


# Consistency reads metrics.months_made_money, the one place the months figure is decided (1262):
# same-day trades, a month made money when its own result is above zero. Worked by hand:
#   same-day: Jan +200 (made), Feb -300 (lost), Mar +100 -40 = +60 (made)  -> 2 of 3
#   held past the day: 30 Jan -> 16 Feb +5,000 and 30 Mar -> 02 Apr +500; counted in no month.
#   Read from the running result of every trade instead it would be Feb +4,700 and Apr +500: 4 of 4.
MONTHS = [
    ("2026-01-12", "09:40", 20, 200, 1),
    ("2026-01-30", "10:00", 17 * 24 * 60 + 4 * 60, 5000, 1),
    ("2026-02-10", "09:40", 20, -300, 1),
    ("2026-03-10", "09:40", 20, 100, 1),
    ("2026-03-11", "09:40", 20, -40, 1),
    ("2026-03-30", "14:00", 3 * 24 * 60 - 4 * 60, 500, 1),
]


def _consistency(html: str) -> tuple[list[str], int]:
    row = re.search(r'<li class="hm-hab__row" data-habit="Consistency">.*?</li>', html, re.S)
    assert row is not None, "no Consistency row on Home"
    figs = re.findall(r'<span class="hm-hab__fig num">(\d+)</span>', row.group(0))
    return figs, len(re.findall(r'class="hm-dot hm-dot--', row.group(0)))


def test_homes_consistency_is_the_process_pages_months_figure(client, engine):
    made_up(engine, MONTHS)
    figs, dots = _consistency(client.get("/").text)
    assert figs == ["2", "1"]  # Months that made money, Months that lost
    assert dots == 3  # a dot a month counted: M
    said = re.search(r"Made money in (\d+) of (\d+) months?\.", words(client.get("/process").text))
    assert said is not None and (said[1], said[2]) == ("2", "3")
    assert (int(figs[0]), int(figs[0]) + int(figs[1])) == (int(said[1]), int(said[2]))


def test_home_and_process_take_the_months_from_one_function(client, engine, monkeypatch):
    """Whatever months_made_money decides, Home's row and /process say it: they cannot disagree."""
    from services.production.mirror import metrics as mx

    made_up(engine, MONTHS)
    said = (("2026-01", True), ("2026-02", False), ("2026-03", False), ("2026-04", False))
    monkeypatch.setattr(
        mx, "months_made_money", lambda trips: mx.MonthsMadeMoney(1, 4, frozenset(), said)
    )
    figs, dots = _consistency(client.get("/").text)
    assert figs == ["1", "3"] and dots == 4
    assert "Made money in 1 of 4 months." in words(client.get("/process").text)


def test_habit_names_and_sides_are_signed(client, engine):
    made_up(engine, OPPOSITE)
    html = client.get("/").text
    names = re.findall(r'data-habit="([^"]+)"', html)
    assert names and set(names) <= {
        "After a win or loss",
        "First 30 minutes",
        "Size",
        "Risk",
        "Consistency",
    }
    side = re.compile(
        r"After a loss|After a win|First 30 minutes|The rest|Usual \d+ lots?|"
        r"\d+ lots or more|Best \d+ wins|Worst \d+ trades|Months that made money|"
        r"Months that lost"
    )
    for label in re.findall(r'<span class="hm-hab__label">([^<]+)</span>', html):
        assert side.fullmatch(unescape(label)), label


# ---------- removed: the old blocks are gone from Home ----------


def test_the_old_home_blocks_are_gone(client):
    html = client.get("/").text
    body = html[html.index("<main") :]
    assert "process-preview" not in body and "challenge__home" not in body
    assert "Days worth a look" not in body and "Latest Journals" not in body
    assert '<p class="body"><a class="link" href="/rules">Your rules</a></p>' not in body
    assert "in review is ready" not in body
