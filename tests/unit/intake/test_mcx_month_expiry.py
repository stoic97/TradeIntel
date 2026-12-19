"""TICKET-1300: an MCX contract written with its month and no day expires on MCX's own day.

Fyers writes an MCX option as underlying, year, month, strike and side, with no day
(``CRUDEOIL26DEC7900CE``). Each MCX underlying Scope has a profile for carries MCX's futures and
options expiry rule, cited with its source and the day it was read; MCX's days come from the
calendar Scope already keeps (its holiday circulars and the sessions file). Every expected day
below was worked by hand from the rule and MCX's 2026 calendar before the code was run, and the
2026 option days are checked against the days the exchange's bulletins relay (Zerodha's MCX
expiry bulletins, one per month), a source independent of the profiles. Every trade is made up.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from scripts import make_fyers_fixture as fixture
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.profiles import registry as reg
from services.shared.schemas.ctr_v1 import OptionType, Segment

PROFILE_DIR = Path("services/production/ctr/profiles")
UNDERLYINGS = ("CRUDEOIL", "CRUDEOILM", "GOLD", "GOLDM", "SILVERM")
READ_ON = date(2026, 12, 18)


def profile(symbol: str) -> reg.InstrumentProfile:
    return reg.get(reg.load_all(PROFILE_DIR), "MCX", symbol)


def expiry(symbol: str, kind: str, year: int, month: int) -> date:
    rule = getattr(reg, "month_only_expiry", None)
    assert rule is not None, "no rule in Scope gives the day a month-only MCX contract expires"
    return rule(profile(symbol), kind, year, month)


def not_held(symbol: str, kind: str, year: int, month: int) -> str:
    """The reason a month-only contract cannot be dated; fails if a day comes back."""
    from services.production.ctr.profiles import month_expiry

    try:
        got = expiry(symbol, kind, year, month)
    except month_expiry.NotHeld as exc:
        return str(exc)
    raise AssertionError(f"{symbol} {kind} {year}-{month:02d} was dated {got}, not refused")


# ---------- gate 1: each underlying carries MCX's futures and options rule, cited ----------


@pytest.mark.parametrize("symbol", UNDERLYINGS)
def test_each_mcx_underlying_carries_its_futures_and_options_rule_with_source_and_date(symbol):
    spec = getattr(profile(symbol), "month_expiry", None)
    assert spec is not None, f"{symbol} carries no expiry rule"
    for kind in ("futures", "options"):
        rules = spec.rules.get(kind, ())
        assert rules, f"{symbol} has no {kind} rule"
        for rule in rules:
            assert "MCX" in rule.source, f"{symbol} {kind}: the source is MCX's own document"
            assert rule.read_on == READ_ON


def test_a_rule_without_its_source_or_the_day_it_was_read_does_not_load(tmp_path):
    good = (PROFILE_DIR / "MCX_GOLDM.yaml").read_text(encoding="utf-8")
    for broken in (
        good.replace('      read_on: "2026-12-18"\n', "", 1),
        good.replace("      source: >-\n", "      unsourced: >-\n", 1),
    ):
        assert broken != good
        (tmp_path / "MCX_GOLDM.yaml").write_text(broken, encoding="utf-8")
        with pytest.raises(reg.InvalidProfile):
            reg.load_all(tmp_path)


def test_mcx_holidays_come_from_the_calendar_scope_keeps():
    """3 Apr 2026 is Good Friday, MCX shut all day in mcx_sessions.yaml: the Gold Mini April
    future's 5th falls on a Sunday, so it moves back past Saturday and the holiday to 2 Apr.
    Told 3 Apr was open, the same rule stops there: the holiday is the calendar's, not code's."""
    assert expiry("GOLDM", "futures", 2026, 4) == date(2026, 4, 2)

    def open_on_good_friday(day: date) -> bool:
        return day.weekday() < 5

    assert reg.month_only_expiry(
        profile("GOLDM"), "futures", 2026, 4, is_open=open_on_good_friday
    ) == date(2026, 4, 3)


# ---------- gate 2: a month-only contract resolves to that month's day, by hand ----------


def test_crude_december_2026_the_19th_a_saturday():
    """MCX lists the December 2026 crude future on Fri 18 Dec (the 19th is a Saturday). The
    option expires two business days before: Thu 17 Dec is one, Wed 16 Dec is two."""
    assert expiry("CRUDEOIL", "futures", 2026, 12) == date(2026, 12, 18)
    assert expiry("CRUDEOIL", "options", 2026, 12) == date(2026, 12, 16)
    assert expiry("CRUDEOILM", "options", 2026, 12) == date(2026, 12, 16)


def test_crude_january_2026_counts_a_partial_holiday_as_a_business_day():
    """Future Fri 16 Jan 2026. Thu 15 Jan had its morning session shut (municipal elections)
    and its evening open: a business day, one. Wed 14 Jan is two. MCX's bulletin: 14 Jan."""
    assert expiry("CRUDEOIL", "options", 2026, 1) == date(2026, 1, 14)


def test_gold_mini_march_2026_across_a_weekend_and_two_partial_holidays():
    """The option is on the April future, 2 Apr 2026. Its tender period is its last three
    business days: 2 Apr, 1 Apr, 31 Mar (morning shut, Mahavir Jayanti) - first day 31 Mar.
    Three business days before: Mon 30 Mar, Fri 27 Mar (Sat 28 and Sun 29 skipped),
    Thu 26 Mar (morning shut, Ram Navami). So 26 Mar."""
    assert expiry("GOLDM", "options", 2026, 3) == date(2026, 3, 26)


def test_gold_mini_january_2026_does_not_count_the_budget_sunday():
    """Future Thu 5 Feb; tender 5, 4, 3 Feb, first day Tue 3 Feb. Three business days before:
    Mon 2 Feb, then Sun 1 Feb is skipped though MCX held a budget-day session (a weekend session
    is not a business day), Fri 30 Jan, Thu 29 Jan. MCX/TRD/387/2025's calendar: January 29, 2026."""
    assert expiry("GOLDM", "options", 2026, 1) == date(2026, 1, 29)


def test_gold_and_silver_mini_futures_on_a_weekend():
    """GOLD's 5 Dec 2026 is a Saturday: Fri 4 Dec. SILVERM's last day of February 2026, the
    28th, is a Saturday: Fri 27 Feb."""
    assert expiry("GOLD", "futures", 2026, 12) == date(2026, 12, 4)
    assert expiry("SILVERM", "futures", 2026, 2) == date(2026, 2, 27)


def test_silver_mini_december_2026_is_the_fourth_last_business_day():
    """Thu 31 Dec is one, Wed 30 two, Tue 29 three, Mon 28 Dec four."""
    assert expiry("SILVERM", "options", 2026, 12) == date(2026, 12, 28)


# The days the exchange's MCX bulletins relay for 2026's options (Zerodha marketintel, one
# bulletin a month, January to December 2026), typed from them, not from the profiles.
RELAYED_2026 = {
    "CRUDEOIL": (14, 17, 17, 16, 14, 16, 16, 17, 17, 15, 17, 16),
    "GOLD": (27, 27, 24, 30, 27, 30, 29, 31, 25, 30, 27, 31),
    "GOLDM": (29, 26, 26, 28, 29, 26, 29, 28, 25, 29, 27, None),
}


@pytest.mark.parametrize("symbol", sorted(RELAYED_2026))
def test_every_2026_option_day_is_the_one_the_exchange_relayed(symbol):
    for month, day in enumerate(RELAYED_2026[symbol], start=1):
        if day is not None:
            assert expiry(symbol, "options", 2026, month) == date(2026, month, day), month


def test_a_day_the_calendar_cannot_speak_for_is_refused_not_guessed():
    """The Gold Mini December 2026 option needs the January 2027 future's days, and the
    January 2027 crude option the days before its 19 Jan 2027 future. MCX's calendar held here
    ends 31 Dec 2026: no 2027 holiday circular from MCX could be found on 19 Dec 2026, so each
    is refused with that reason, never dated on a guessed calendar."""
    said = "MCX's 2027 holiday list isn't held in Scope yet, so its trading days from 1 Jan 2027"
    assert said in not_held("GOLDM", "options", 2026, 12)
    assert said in not_held("CRUDEOIL", "options", 2027, 1)


def test_a_contract_older_than_the_calendar_is_refused_in_words_a_trader_reads():
    """MCX's calendar held here starts 25 Dec 2025, so January 2026 is its first whole month.
    A contract of an earlier month (most of a trader's history) is refused by its age, not
    by a rule's internals."""
    for symbol, kind, year, month in (
        ("CRUDEOIL", "futures", 2025, 12),
        ("CRUDEOIL", "options", 2025, 11),
        ("GOLDM", "options", 2024, 6),
    ):
        assert not_held(symbol, kind, year, month) == (
            "MCX's expiry days before 2026 aren't held in Scope yet"
        )


def test_a_month_no_rule_holds_for_is_refused_with_its_reason():
    assert "no options expiry rule is held" in not_held("SILVERM", "options", 2026, 11)
    assert "no rule is held" in not_held("WIDGETOIL", "options", 2026, 12)


# ---------- gate 3: Fyers' Commodity rows read into fills with that day ----------


def read(rows: list[tuple]):
    found = oc.adapter_for("fyers_tradebook_v1")
    assert found is not None
    body = pl.text_of(fixture.build(rows))
    return found.parse(body.splitlines(), trader_id="t", raw_hash="0" * 64)


def one_fill(rows: list[tuple]):
    got = read(rows)
    assert len(got.fills) == 1, [r.reason for r in got.rejected]
    return got.fills[0]


def row(name: str, qty: str = "100", price: str = "90", value: str = "9,000.00") -> tuple:
    return (name, "11 Nov 2026, 07:00:00 PM", "BUY", "Intraday", qty, price, value,
            "Commodity", "1.8E+15", "2.6E+13")  # fmt: skip


def test_a_fyers_commodity_option_is_mcxs_contract_on_its_day():
    fill = one_fill([row("CRUDEOIL26DEC7900CE")])
    assert (fill.exchange, fill.segment, fill.symbol) == ("MCX", Segment.OPT, "CRUDEOIL")
    assert (fill.expiry, fill.strike, fill.option_type) == (date(2026, 12, 16), 7900, OptionType.CE)


def test_a_fyers_commodity_future_is_mcxs_contract_on_its_day():
    fill = one_fill([row("CRUDEOILM26DECFUT", "10", "6000", "60,000.00")])
    assert (fill.exchange, fill.segment, fill.symbol) == ("MCX", Segment.FUT, "CRUDEOILM")
    assert fill.expiry == date(2026, 12, 18) and fill.strike is None


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("GOLDM26DEC130000CE", "MCX's 2027 holiday list isn't held in Scope yet"),
        ("CRUDEOIL27JAN7900CE", "MCX's 2027 holiday list isn't held in Scope yet"),
        ("SILVERM26NOV150000PE", "no options expiry rule is held"),
        ("NATURALGAS26DEC300CE", "no MCX profile"),
    ],
)
def test_a_commodity_whose_day_cannot_be_placed_stays_refused_with_its_reason(name, words):
    from services.production.api import row_words

    got = read([row(name)])
    assert got.fills == []
    (refused,) = got.rejected
    assert words in refused.reason
    assert row_words.plain(refused.reason) == row_words.CONTRACT_NOT_TOLD_APART


def test_an_old_fyers_commodity_trade_stays_refused_and_says_why_in_a_traders_words():
    """A made-up October 2025 crude option traded on 10 Oct 2025, before MCX's calendar held
    here: refused, the stored reason says MCX's days before 2026 aren't held, and the page
    shows the signed line A as for any contract it cannot tell apart."""
    from services.production.api import row_words

    old = ("CRUDEOIL25OCT5600CE", "10 Oct 2025, 07:00:00 PM", "BUY", "Intraday", "100", "90",
           "9,000.00", "Commodity", "1.8E+15", "2.6E+13")  # fmt: skip
    got = read([old])
    assert got.fills == []
    (refused,) = got.rejected
    assert refused.reason == (
        "commodity contract 'CRUDEOIL25OCT5600CE' names its month but not its expiry day, and "
        "MCX's day cannot be placed: MCX's expiry days before 2026 aren't held in Scope yet"
    )
    assert row_words.plain(refused.reason) == row_words.CONTRACT_NOT_TOLD_APART
