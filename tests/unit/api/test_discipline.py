"""TICKET-1298: discipline score and discipline cost, from his own rules only.

The definition is rikk's, signed on the ticket (comment 18544) and written into
docs/product/definitions_v1.md section 11. The page's words are D9-signed in comment 18572
(the words in 18571). The hand-worked fixture below is written from that definition, never
from the program's output: each figure's arithmetic is in a comment beside it.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import adherence as A
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words

MODULE = "services.production.rules.discipline"
DEFINITIONS = Path("docs/product/definitions_v1.md")
TEMPLATES = Path("services/production/api/templates")

# The signed words (comment 18571, signed in 18572), typed from the comment.
TITLE = "Discipline score and cost"
INTRO = (
    "Counted from the rules you set, trade by trade. A rule counts only for trades opened "
    "after you set it."
)
NO_RULES = "Set your rules to see this."
SET_A_RULE = "Set a rule"
NONE_BROKE = "No trade broke a rule."
BROKE_HEADING = "Broke a rule"
KEPT_HEADING = "Kept every rule"


def _module():
    assert importlib.util.find_spec(MODULE) is not None, "no discipline module yet"
    return importlib.import_module(MODULE)


@dataclass(frozen=True)
class T:
    """A trade as adherence reads it: only what the rules and the figures need."""

    trip_id: str
    trading_day: str
    entry_ts: datetime
    exit_ts: datetime
    net: Decimal
    lots: int = 1

    @property
    def is_loss(self) -> bool:
        return self.net < 0


IST = timedelta(hours=5, minutes=30)
SET_AT = datetime(2026, 9, 30, 3, 0, tzinfo=UTC)  # before every trade below
RULE = A.Rule(1, "most_trades", 1, SET_AT, "2026-09-30", None, "At most 1 trade in a day")


def _day(n: int) -> str:
    return (datetime(2026, 10, 1, tzinfo=UTC) + timedelta(days=n)).date().isoformat()


def _trade(n: int, day: int, hour: int, net: str) -> T:
    opened = datetime.fromisoformat(f"{_day(day)}T{hour:02d}:00:00+00:00")
    return T(f"t{n}", _day(day), opened, opened + timedelta(minutes=20), Decimal(net))


def fixture(days: int, second_on: int) -> list[T]:
    """One trade a day at 04:00 UTC making ₹100; on the first ``second_on`` days, a second
    trade at 05:00 UTC losing ₹150. With "At most 1 trade in a day", every first trade keeps
    the rule and every second one breaks it."""
    trades = [_trade(d, d, 4, "100") for d in range(days)]
    trades += [_trade(100 + d, d, 5, "-150") for d in range(second_on)]
    # One trade before the rule was set: never governed (a rule never reaches back).
    trades.append(T("before", "2026-09-29", SET_AT - timedelta(days=1), SET_AT, Decimal("-999")))
    return trades


# ---------- gate 4: every figure equals the hand-worked fixture ----------


def test_the_score_and_cost_equal_the_hand_worked_fixture():
    d = _module().reckon([RULE], fixture(days=32, second_on=8))
    # Governed: 32 first trades + 8 second trades = 40; the trade before the rule is not.
    assert d.governed == 40
    # Kept every rule: the 32 first trades. Broke one: the 8 second trades.
    assert (d.kept, d.broke) == (32, 8)
    # Score: 32 of 40 kept = 80 of every 100.
    assert d.score == 80
    # Cost: 8 trades that broke the rule x (-150) = -1,200 rupees.
    assert d.cost == Decimal("-1200")


def test_under_thirty_governed_trades_there_is_no_score_but_there_is_a_count():
    d = _module().reckon([RULE], fixture(days=10, second_on=4))
    # 10 + 4 = 14 governed, under the framework's 30.
    assert d.governed == 14
    assert d.score is None
    # The cost is still the sum it is: 4 x (-150) = -600.
    assert d.cost == Decimal("-600")


def test_the_score_rounds_half_up_to_a_whole_number():
    d = _module().reckon([RULE], fixture(days=33, second_on=7))
    # 33 kept of 40 = 82.5 of every 100, which rounds up to 83.
    assert (d.kept, d.governed, d.score) == (33, 40, 83)


def test_each_broken_trade_names_the_rule_it_broke_and_a_kept_trade_names_none():
    d = _module().reckon([RULE], fixture(days=32, second_on=8))
    broke = [g for g in d.trades if not g.kept]
    kept = [g for g in d.trades if g.kept]
    assert {g.trip_id for g in broke} == {f"t{100 + i}" for i in range(8)}
    assert all(g.broke == ("At most 1 trade in a day",) for g in broke)
    assert all(g.broke == () for g in kept)
    assert "before" not in {g.trip_id for g in d.trades}


def test_no_rules_means_no_figure():
    d = _module().reckon([], fixture(days=32, second_on=8))
    assert d.rules_set is False
    assert d.governed == 0 and d.score is None


def test_the_minimum_is_the_frameworks_own():
    assert _module().MINIMUM == A.VERDICT_AT == 30


# ---------- gate 1: the definition is in definitions_v1.md ----------


def test_the_definition_is_written_down_as_signed():
    text = DEFINITIONS.read_text(encoding="utf-8")
    assert "## 11. Discipline score and discipline cost" in text
    section = text.split("## 11. Discipline score and discipline cost", 1)[1]
    for phrase in (
        "comment 18544",
        "the trades governed by at least one of his rules",
        "kept every rule that governed them",
        "out of 100",
        "the net after charges of the governed trades that broke at least one rule",
        "before charges",
        "Set your rules to see this",
        "never against rules Scope invented",
    ):
        assert phrase in section, phrase


# ---------- the page ----------


def _trader_id(engine) -> int:
    with make_session(engine) as sess:
        return sess.scalars(select(m.Trader.id).order_by(m.Trader.id)).first()


def _rule_from_the_start(engine, value: int = 1) -> None:
    """A standing "at most N trades in a day" rule dated before every trade in the file."""
    with make_session(engine) as sess:
        sess.add(
            m.RuleDeclaration(
                trader_id=_trader_id(engine),
                text=f"At most {value} trade in a day",
                declared_at=datetime(2000, 1, 1, tzinfo=UTC),
                factor="most_trades",
                value=value,
                applies_from="2000-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page).replace(" .", ".")).strip()


def main_of(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def test_signed_out_it_asks_for_sign_in(engine):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    r = TestClient(create_app()).get("/rules/discipline", follow_redirects=False)
    assert r.status_code == 303


def test_with_no_rules_set_it_shows_one_line_and_a_tap_to_set_them(client):
    send(client)
    page = client.get("/rules/discipline")
    assert page.status_code == 200
    said = words(main_of(page.text))
    assert NO_RULES in said
    assert re.search(r'href="/rules/set"[^>]*>\s*' + SET_A_RULE, page.text)
    for absent in ("Kept your rules on", "on the", BROKE_HEADING, KEPT_HEADING):
        assert absent not in said, absent


def test_with_a_rule_each_figure_opens_its_trades_split_kept_and_broke(client, engine):
    send(client)
    _rule_from_the_start(engine, value=1)
    page = client.get("/rules/discipline").text
    said = words(main_of(page))
    assert TITLE in said and INTRO in said
    assert BROKE_HEADING in said and KEPT_HEADING in said
    assert 'id="broke"' in page and 'id="kept"' in page
    # The cost opens the trades that broke a rule; the score's count opens the kept ones.
    assert re.search(r'class="figure-link" href="#broke"', page)
    assert re.search(r'class="figure-link" href="#kept"', page)
    # Every row of the broke list names the rule it broke.
    broke = page.split('id="broke"', 1)[1].split("</table>", 1)[0]
    rows = re.findall(r"<tr>.*?</tr>", broke, re.DOTALL)[1:]
    assert rows, "a rule of one trade a day on a file with busy days broke on some trades"
    assert all("At most 1 trade in a day" in r for r in rows)


def test_the_page_counts_agree_with_each_other(client, engine):
    send(client)
    _rule_from_the_start(engine, value=1)
    said = words(main_of(client.get("/rules/discipline").text))
    found = re.search(r"([\d,]+) of ([\d,]+) trades kept every rule that applied to them", said)
    governed_line = re.search(r"Not enough trades yet: ([\d,]+) of 30 trades", said)
    assert found or governed_line
    if found:
        kept, governed = (int(x.replace(",", "")) for x in found.groups())
        score = re.search(r"Kept your rules on (\d+) of every 100 trades\.", said)
        assert score and governed >= 30
        expected = (Decimal(kept) * 100 / Decimal(governed)).quantize(Decimal(1), "ROUND_HALF_UP")
        assert int(score.group(1)) == int(expected)


def test_rules_you_set_links_to_it(client):
    page = client.get("/rules").text
    assert re.search(r'href="/rules/discipline"[^>]*>\s*' + TITLE, page)


# ---------- gate 5: the guards move for these two named figures only ----------


def test_the_never_use_word_is_allowed_only_inside_the_two_named_figures():
    from tests.helpers import no_claims as guard

    assert "discipline" in NEVER_USED
    assert getattr(guard, "NAMED_FIGURES", None) == ("discipline score", "discipline cost")
    # Inside a named figure, it passes; anywhere else on any template, it still fails.
    assert not guard.never_used_in("Discipline score and cost on this page.")
    assert guard.never_used_in("Trade with more discipline.") == ["discipline"]
    assert guard.never_used_in("Discipline is what this page counts.") == ["discipline"]
    # Another never-use word is refused as before, named figure or not.
    assert guard.never_used_in("A discipline score for your edge.") == ["edge"]


def test_the_page_makes_no_claim_and_says_no_grade(client, engine):
    send(client)
    _rule_from_the_start(engine, value=1)
    said = words(main_of(client.get("/rules/discipline").text)).lower()
    for pattern, why in CLAIM_PATTERNS:
        assert not re.search(pattern, said), why
    for other in ("better", "worse", "good", "bad", "other traders", "average trader"):
        assert other not in said, other


def test_no_other_page_or_template_uses_the_word():
    found = [
        p.relative_to(TEMPLATES).as_posix()
        for p in TEMPLATES.rglob("*.html")
        if re.search(r"\bdiscipline\b", p.read_text(encoding="utf-8").lower())
    ]
    assert sorted(found) == ["rules.html", "rules_discipline.html"]
