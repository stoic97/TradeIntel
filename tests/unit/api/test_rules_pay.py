"""TICKET-1399: "Does keeping it pay?" on Your rules (epic 1395).

Gate (from the ticket, numbered as it numbers them):
1. The two sides are ``rule_adherence.reckon``'s governed trades (definitions_v1 section 12), each
   at the net every page prints (``SM.trade_nets``): "Kept your rule(s)" = trades that broke none;
   "Broke it / Broke one" = trades that broke at least one. Each side shows its trade count and
   "Total {net}"; "Each {total / trades}" only once each side has 10 trades, until then one line
   says so.
2. The answer line shows only once each side has 10 trades: "Yes. ... better ..." when kept-each is
   higher; "Not so far. ... worse ..." when lower; "About the same, on average." when equal; plural
   forms with 2 or 3 rules ("kept them", "broke one").
3. "How is this counted?" opens on tap (a details element) and says which trades, kept or broke
   (with the rule's own example when the rule is "most trades"), Total, and Each.
4. "Total" says after or before charges by the adherence page's own test, so the two pages never
   disagree. "In full" opens /rules/kept.
5. The card shows only when he has a rule; nothing here is stored.

Every record is made up. NIFTY option trades of one lot (50), no charges in the file, so a
trade's net is its sell value less its buy value. Each figure below is worked by hand from the
rows, before any run.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import func, select

from services.production.charges import record as charge_record
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.read_again import HEADER, _row, send
from tests.helpers.read_again import words as _words

MINUS = "−"

# Ten trading days of Jan 2024 (the option expires on the 25th), two trades a day.
DAYS = [
    "2024-01-02",
    "2024-01-03",
    "2024-01-04",
    "2024-01-05",
    "2024-01-08",
    "2024-01-09",
    "2024-01-10",
    "2024-01-11",
    "2024-01-12",
    "2024-01-15",
]


def _file(first_sell: int, second_sell: int) -> bytes:
    """Two trades a day on each of DAYS: bought at 5,000, sold at first_sell then second_sell."""
    rows = [HEADER]
    for d in DAYS:
        rows += [
            _row(d, "09:30:00", "BUY", 5000),
            _row(d, "09:40:00", "SELL", first_sell),
            _row(d, "10:00:00", "BUY", 5000),
            _row(d, "10:10:00", "SELL", second_sell),
        ]
    return "\n".join(rows).encode() + b"\n"


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page).replace(" .", ".")).strip()


def _add(engine, kind: str, value: int) -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="x",
                declared_at=datetime(2023, 12, 31, tzinfo=UTC),
                factor=kind,
                value=value,
                applies_from="2024-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()


def _pay(page: str) -> str | None:
    found = re.search(r'<section[^>]*data-block="pay"[^>]*>.*?</section>', page, re.DOTALL)
    return found.group(0) if found else None


def _side(pay: str, name: str) -> str:
    found = re.search(rf'<div[^>]*data-side="{name}"[^>]*>.*?</div>', pay, re.DOTALL)
    assert found, f"no {name} side"
    return found.group(0)


# ---------- gate 1 and 2: the sides, and the answer once each has 10 trades ----------


def test_kept_did_better_one_rule(client, engine):
    # At most 1 trade in a day: each day's 1st trade kept it, its 2nd broke it.
    # Kept: 10 trades of 5,100 - 5,000 = +100: Total +1,000, Each +1,000 / 10 = +100.
    # Broke: 10 trades of 4,950 - 5,000 = -50: Total -500, Each -500 / 10 = -50.
    # Kept each less broke each: 100 - (-50) = 150 better.
    send(client, _file(5100, 4950))
    _add(engine, "most_trades", 1)
    pay = _pay(client.get("/rules").text)
    said = words(pay)
    assert "Yes. A trade that kept it did ₹150 better than one that broke it, on average." in said
    kept, broke = words(_side(pay, "kept")), words(_side(pay, "broke"))
    assert kept == "Kept the rule 10 trades Total +₹1,000 Each +₹100", kept
    assert broke == f"Broke it 10 trades Total {MINUS}₹500 Each {MINUS}₹50", broke
    assert "shows once each side has" not in said
    # the answer comes first, then the sides
    assert said.index("Yes.") < said.index("Kept the rule")


def test_kept_did_worse(client, engine):
    # Kept (1st): 4,950 - 5,000 = -50 each, Total -500; broke (2nd): +100 each, Total +1,000.
    # -50 - 100 = -150: 150 worse.
    send(client, _file(4950, 5100))
    _add(engine, "most_trades", 1)
    said = words(_pay(client.get("/rules").text))
    assert (
        "Not so far. A trade that kept it did ₹150 worse than one that broke it, on average."
        in said
    )
    assert "Yes." not in said


def test_about_the_same(client, engine):
    # Both trades +100: kept each +100, broke each +100, a difference of 0.
    send(client, _file(5100, 5100))
    _add(engine, "most_trades", 1)
    said = words(_pay(client.get("/rules").text))
    assert "About the same, on average." in said
    assert "Yes." not in said and "Not so far." not in said


def test_two_rules_say_them_and_one(client, engine):
    # At most 5 lots a trade: every trade is 1 lot, so it breaks none. The trades that kept both
    # are the 1st of each day, those that broke one the 2nd: as test_kept_did_better_one_rule.
    send(client, _file(5100, 4950))
    _add(engine, "most_trades", 1)
    _add(engine, "most_lots", 5)
    pay = _pay(client.get("/rules").text)
    said = words(pay)
    assert (
        "Yes. A trade that kept them did ₹150 better than one that broke one, on average." in said
    )
    assert words(_side(pay, "kept")).startswith("Kept your rules 10 trades")
    assert words(_side(pay, "broke")).startswith("Broke one 10 trades")


def test_under_ten_a_side_no_each_and_no_answer(client, engine):
    # tests.helpers.read_again.FILE: two trades a day on 02, 03, 04 Jan 2024.
    # At most 1: kept (1st of each day) -500, +100, +40 = -360 on 3 trades;
    # broke (2nd) -300, +500, +60 = +260 on 3 trades.
    send(client)
    _add(engine, "most_trades", 1)
    pay = _pay(client.get("/rules").text)
    said = words(pay)
    assert words(_side(pay, "kept")) == f"Kept the rule 3 trades Total {MINUS}₹360"
    assert words(_side(pay, "broke")) == "Broke it 3 trades Total +₹260"
    assert "Each" not in words(_side(pay, "kept")) + words(_side(pay, "broke"))
    assert '"Each" shows once each side has 10 trades, so a few can\'t mislead you.' in said
    for answer in ("Yes.", "Not so far.", "About the same"):
        assert answer not in said


def test_the_figures_open_the_trades_behind_them(client, engine):
    send(client, _file(5100, 4950))
    _add(engine, "most_trades", 1)
    pay = _pay(client.get("/rules").text)
    kept, broke = _side(pay, "kept"), _side(pay, "broke")
    # count, Total and Each each open their own side's list on the adherence page
    assert kept.count('href="/rules/kept#kept"') == 3, kept
    assert broke.count('href="/rules/kept#broke"') == 3, broke


def test_the_old_card_lines_are_gone(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    said = words(_pay(client.get("/rules").text))
    assert "Rule adherence" not in said and "P&L on rule breaches" not in said


# ---------- gate 3: how it is counted ----------


def test_how_is_this_counted_opens_on_tap_and_names_each_figure(client, engine):
    send(client)
    _add(engine, "most_trades", 2)
    pay = _pay(client.get("/rules").text)
    how = re.search(r"<details[^>]*>.*?</details>", pay, re.DOTALL)
    assert how, "no details element"
    said = words(how.group(0))
    assert said.startswith("How is this counted?")
    assert (
        "Which trades: every trade you opened while the rule was in force, from the day you set it."
        in said
    )
    assert (
        'Kept or broke: a trade "broke it" when that trade went past the rule, for example your '
        '3rd trade on a day you\'d said "At most 2 trades in a day". Every other trade it covered '
        '"kept it".'
    ) in said
    assert (
        "Each: the total divided by the number of trades, so two groups of different sizes can "
        "be compared."
    ) in said
    assert "title=" not in how.group(0)  # nothing hover-only


def test_the_example_is_the_rules_own_and_only_for_most_trades(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    said = words(_pay(client.get("/rules").text))
    assert 'your 2nd trade on a day you\'d said "At most 1 trade in a day"' in said


def test_no_example_for_another_kind(client, engine):
    send(client)
    _add(engine, "most_lots", 5)
    said = words(_pay(client.get("/rules").text))
    assert "for example" not in said
    assert 'a trade "broke it" when that trade went past the rule. Every other trade' in said


def test_two_rules_which_trades_reads_plural(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    _add(engine, "most_lots", 5)
    said = words(_pay(client.get("/rules").text))
    assert (
        "Which trades: every trade you opened while your rules were in force, from the day you "
        "set each." in said
    )


# ---------- gate 4: after or before charges, as the adherence page says it ----------


def test_before_charges_on_both_pages(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    said = words(_pay(client.get("/rules").text))
    assert (
        "Total: what those trades came to together, before charges: your file doesn't carry "
        "them, so brokerage, taxes and fees are not taken off."
    ) in said
    assert "before charges" in words(client.get("/rules/kept").text)


def test_after_charges_on_both_pages(client, engine, monkeypatch):
    send(client)
    _add(engine, "most_trades", 1)
    monkeypatch.setattr(charge_record, "calculated", lambda sess, imp: True)
    said = words(_pay(client.get("/rules").text))
    assert (
        "Total: what those trades came to together, after charges (brokerage, taxes and fees "
        "taken off)."
    ) in said
    assert "after charges" in words(client.get("/rules/kept").text)


def test_in_full_opens_the_adherence_page(client, engine):
    send(client)
    _add(engine, "most_trades", 1)
    pay = _pay(client.get("/rules").text)
    assert re.search(r'<a[^>]*href="/rules/kept"[^>]*>In full ›</a>', pay)


# ---------- gate 5: only with a rule; nothing stored ----------


def test_no_rule_no_card(client, engine):
    send(client, _file(5100, 4950))
    page = client.get("/rules").text
    assert _pay(page) is None and "Does keeping it pay?" not in page


def test_reading_the_card_stores_nothing(client, engine):
    send(client, _file(5100, 4950))
    _add(engine, "most_trades", 1)

    def rows() -> dict[str, int]:
        with make_session(engine) as sess:
            return {
                t.name: sess.scalar(select(func.count()).select_from(t))
                for t in m.Base.metadata.sorted_tables
            }

    before = rows()
    assert _pay(client.get("/rules").text)
    assert rows() == before
