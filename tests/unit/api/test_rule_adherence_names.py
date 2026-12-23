"""TICKET-1298: the page's figures carry desk names and exact formulas.

"Discipline score" becomes Rule adherence: governed trades that kept every rule in force, per 100
governed trades. "Discipline cost" becomes P&L on rule breaches: the signed net after charges of
the governed trades that broke at least one rule. It can be a gain, so it is never called a cost,
and it always shows its sign. The words are D9-signed on 1309 (comment 18608, signed in 18609),
not on this ticket. The fixture's arithmetic is written beside it, from the definition.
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
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words


@dataclass(frozen=True)
class T:
    trip_id: str
    trading_day: str
    entry_ts: datetime
    exit_ts: datetime
    net: Decimal
    lots: int = 1

    @property
    def is_loss(self) -> bool:
        return self.net < 0


SET_AT = datetime(2026, 9, 30, 3, 0, tzinfo=UTC)
RULE = A.Rule(1, "most_trades", 1, SET_AT, "2026-09-30", None, "At most 1 trade in a day")


def _day(n: int) -> str:
    return (datetime(2026, 10, 1, tzinfo=UTC) + timedelta(days=n)).date().isoformat()


def _trade(n: int, day: int, hour: int, net: str) -> T:
    opened = datetime.fromisoformat(f"{_day(day)}T{hour:02d}:00:00+00:00")
    return T(f"t{n}", _day(day), opened, opened + timedelta(minutes=20), Decimal(net))


def fixture(days: int, second_on: int, second_net: str = "-150") -> list[T]:
    """One trade a day making 100; on the first ``second_on`` days a second trade of
    ``second_net``. With "At most 1 trade in a day" every second trade breaks the rule."""
    trades = [_trade(d, d, 4, "100") for d in range(days)]
    trades += [_trade(100 + d, d, 5, second_net) for d in range(second_on)]
    return trades


def _rule_from_the_start(engine, value: int = 1) -> None:
    with make_session(engine) as sess:
        trader_id = sess.scalars(select(m.Trader.id).order_by(m.Trader.id)).first()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader_id,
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


MODULE = "services.production.rules.rule_adherence"
TEMPLATES = Path("services/production/api/templates")
DEFINITIONS = Path("docs/product/definitions_v1.md")

# The signed words (1309, comment 18608, signed in 18609), typed from the comment.
TITLE = "Rule adherence and P&L on rule breaches"
ADHERENCE = "Rule adherence"
BREACHES = "P&L on rule breaches"


def _module():
    assert importlib.util.find_spec(MODULE) is not None, "no rule_adherence module yet"
    return importlib.import_module(MODULE)


def reckon(rules, trips):
    """The module's reckoning, each trade at its own whole-rupee net (these nets are already
    whole, so they print as they are)."""
    return _module().reckon(rules, trips, {t.trip_id: t.net for t in trips})


def test_a_profitable_breach_is_a_signed_gain_not_a_cost():
    a = reckon([RULE], fixture(days=30, second_on=5, second_net="200"))
    # Governed: 30 first trades + 5 second trades = 35. Kept: the 30 first trades.
    assert (a.governed, a.kept, a.broke) == (35, 30, 5)
    # Rule adherence: 30 of 35 = 85.71 of every 100, half up to 86.
    assert a.adherence == 86
    # P&L on rule breaches: 5 trades that broke the rule x (+200) = +1,000 rupees, a gain.
    assert a.breach_pnl == Decimal("1000")


def test_a_losing_breach_is_a_signed_loss():
    a = reckon([RULE], fixture(days=32, second_on=8))
    # 8 breaches x (-150) = -1,200 rupees; adherence 32 of 40 = 80.
    assert (a.adherence, a.breach_pnl) == (80, Decimal("-1200"))


def test_the_page_says_the_desk_names_and_signs_the_breach_pnl(client, engine):
    send(client)
    _rule_from_the_start(engine, value=1)
    page = client.get("/rules/kept").text
    said = words(main_of(page))
    for name in (TITLE, ADHERENCE, BREACHES):
        assert name in said, name
    lead = re.search(
        r"([+\u2212−]?₹[\d,]+(?:\.\d+)?) on the [\d,]+ trades? that broke a rule", said
    )
    assert lead, said
    assert lead.group(1)[0] in "+\u2212−" or lead.group(1) == "₹0", "the breach P&L shows its sign"
    assert "cost" not in said.lower()


def test_rules_you_set_links_to_it_by_its_desk_name(client):
    # Since 1396 the tab links it from its quiet links at the foot, "Rule adherence in full ›";
    # the page keeps its desk name as its title.
    page = client.get("/rules").text
    assert re.search(r'href="/rules/kept"[^>]*>\s*Rule adherence in full ›', page)
    assert TITLE.replace("&", "&amp;") in client.get("/rules/kept").text


def test_the_word_discipline_is_back_on_the_never_use_list_everywhere():
    from tests.helpers import no_claims as guard

    assert not hasattr(guard, "NAMED_FIGURES")
    found = [
        p.relative_to(TEMPLATES).as_posix()
        for p in TEMPLATES.rglob("*.html")
        if re.search(r"\bdiscipline\b", p.read_text(encoding="utf-8").lower())
    ]
    assert found == []


def test_the_definition_is_written_with_the_desk_names_and_the_signed_net():
    text = DEFINITIONS.read_text(encoding="utf-8")
    assert "## 12. Rule adherence and P&L on rule breaches" in text
    heading = "## 12. Rule adherence and P&L on rule breaches"
    section = text.split(heading, 1)[1].split("\n## ", 1)[0]
    for phrase in ("comment 18608", "per 100 governed trades", "signed net", "can be a gain"):
        assert phrase in section, phrase
