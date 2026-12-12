"""TICKET-915 gates 1 and 2 as amended on 7 Dec 2026 (ruling 17932, amendment 17940): the day's
question candidates, written from that day's own trades, which describe and never lead.

- Q3: a question may name a counted fact about a trade (it lost, the day's biggest loss); it
  may not state the day's outcome - that waits with the day's shape.
- Q1's condition: no question asks what one visible card already shows (a trade's result,
  size or time), so the one-trade and first-trade sentences are gone.
Beside the second-loss line no candidate is offered at all (rikk, 17949 and 17956).
The page asks only the first candidate (taps.DAY_QUESTIONS); that cap is tested through the
route in tests/unit/api. A day is the trade dicts the Journal page builds, in the order
opened: net, and lots (None on a share)."""

from __future__ import annotations

import itertools
import re
from decimal import Decimal

from services.production.journal import day_questions as dq
from tests.helpers.no_claims import CLAIM_PATTERNS, NEVER_USED

LEADING = [r"\bwhy\b", r"\bbecause\b", r"\bshould\b", r"\bwere you\b"]
RESULT = [
    (r"\b\d+ of (?:your |the )?\d+\b", "a win/loss tally"),
    (r"\bended\b", "says how the day ended"),
    (r"\bdown\b", "says the day's direction"),
    (r"\bnet\b|\bprofit|\bgain", "says the day's result"),
]


def day(*nets, lots=None):
    lots = lots or [None] * len(nets)
    return [
        {"trip_id": f"t{i}", "net": Decimal(n), "lots": size}
        for i, (n, size) in enumerate(zip(nets, lots, strict=False), start=1)
    ]


def texts(trades):
    return [q.text for q in dq.questions_for(trades)]


def leads(text: str) -> str | None:
    """Why a sentence is not a plain description of the day's order, or None if it is."""
    low = text.lower()
    for word in NEVER_USED:
        if re.search(rf"\b{re.escape(word)}\b", low):
            return f"never-use word {word!r}"
    for pattern, why in CLAIM_PATTERNS:
        if re.search(pattern, low):
            return why
    for pattern in LEADING:
        if re.search(pattern, low):
            return f"leads: {pattern}"
    for pattern, why in RESULT:
        if re.search(pattern, low):
            return why
    if "\u20b9" in text or "100" in text:
        return "carries money"
    if text.endswith("?"):
        return "asks instead of describing"
    return None


def all_days():
    """Every short day: nets of -100, 0 and 100 over 1 to 6 trades; sizes 1 to 3 on 2 to 4."""
    for n in range(1, 7):
        for nets in itertools.product(["-100", "0", "100"], repeat=n):
            yield day(*nets)
    for n in range(2, 5):
        for lots in itertools.product([1, 2, 3], repeat=n):
            yield day(*["-100"] * n, lots=list(lots))


DAY_OUTCOME = [
    r"\u20b9",
    r"\bdown\b",
    r"\bup\b",
    r"\bended\b",
    r"\bfinished\b",
    r"\bnet\b",
    r"\bprofit",
    r"\bgain",
    r"\boverall\b",
    r"\bin total\b",
    r"\bby (lunch|the close)\b",
    r"\bthe day'?s (result|net|total|close|outcome)\b",
    r"\bthe day (closed|finished|ended)\b",
    r"\b(green|red) day\b",
    r"\bon the day\b",
]
"""Ways a sentence states how the DAY went (17932 Q3). "The day's biggest loss" names a trade."""

CARD_SHOWS = [
    r"\b(first|second|third|last|\d+(st|nd|rd|th)) trade (lost|made money|was flat|won|closed)",
    r"\bone trade this day\b",
    r"\bat \d+ lots?\b",
    r"\bheld (for )?\d+",
    # TICKET-1012: one trade's time, which its card shows ("09:17 · NIFTY ...")
    r"\b(first|second|third|last|\d+(st|nd|rd|th)) trade (came|was opened|opened)\b",
    r"\b(took|opened) (1|one) trade\b",
]
"""Ways a sentence restates one trade's card - its result, size or time (17932 Q1)."""


def _matches(patterns, text: str) -> list[str]:
    return [p for p in patterns if re.search(p, text.lower())]


def test_the_day_outcome_guard_holds_the_line_the_ruling_draws():
    """17932's own examples: the trade fact passes, the day's outcome does not."""
    assert _matches(DAY_OUTCOME, "You were down \u20b98,000 by lunch, what happened?")
    assert _matches(DAY_OUTCOME, "The day finished 2 trades up.")
    assert _matches(DAY_OUTCOME, "Overall you lost on the day.")
    assert not _matches(DAY_OUTCOME, "Your first trade lost, did you have a target?")
    assert not _matches(DAY_OUTCOME, "After the day's biggest loss you traded 2 more times.")


def test_no_question_states_the_days_outcome():
    sentences = {s for d in all_days() for s in texts(d)}
    assert sentences, "control: the module wrote something"
    assert {s: _matches(DAY_OUTCOME, s) for s in sentences if _matches(DAY_OUTCOME, s)} == {}


SECOND_LOSS_RUN = [r"\blosing trades? in a row\b", r"\blosses in a row\b", r"\bin a row\b"]
"""Ways a sentence restates the run the second-loss line (1150) already names (17949)."""


def test_beside_the_second_loss_line_no_question_restates_its_run():
    """17949: the second-loss line counts as part of the page, so when it shows, no day
    question names the losing run again. Over every generated day, both ways. (17956 goes
    further - no question at all beside the line - tested below.)"""
    days = list(all_days())
    plain = {s for d in days for s in texts(d)}
    assert any(_matches(SECOND_LOSS_RUN, s) for s in plain), "control: the run is asked without it"
    beside = {q.text for d in days for q in dq.questions_for(d, run_said=True)}
    assert {s: _matches(SECOND_LOSS_RUN, s) for s in beside if _matches(SECOND_LOSS_RUN, s)} == {}


def test_beside_the_second_loss_line_no_day_question_is_offered():
    """17956: beside the second-loss line no other candidate takes the run question's place."""
    days = list(all_days())
    assert any(dq.questions_for(d) for d in days), "control: without the line days ask"
    offered = [
        (
            [(str(t["net"]), t["lots"]) for t in d],
            [q.key for q in dq.questions_for(d, run_said=True)],
        )
        for d in days
    ]
    assert [o for o in offered if o[1]] == []


def test_the_card_guard_catches_what_one_card_shows():
    assert _matches(CARD_SHOWS, "Your first trade lost and you traded 8 more times.")
    assert _matches(CARD_SHOWS, "You took one trade this day, at 2 lots.")
    assert not _matches(CARD_SHOWS, "You had 3 losing trades in a row.")
    # TICKET-1012: one trade's time is on its card; a pattern across trades is not
    assert _matches(CARD_SHOWS, "Your first trade came 2 minutes after the open.")
    assert _matches(CARD_SHOWS, "You opened 1 trade in the last hour of the session.")
    assert not _matches(CARD_SHOWS, "You opened 2 trades in the last hour of the session.")
    assert not _matches(
        CARD_SHOWS, "Your next trade came 2 minutes after you closed the one before."
    )
    assert not _matches(CARD_SHOWS, "Your size went from 1 lot to 4 lots between 10:02 and 10:41.")


def test_no_question_asks_what_one_card_already_shows():
    sentences = {s for d in all_days() for s in texts(d)}
    assert {s: _matches(CARD_SHOWS, s) for s in sentences if _matches(CARD_SHOWS, s)} == {}


def test_the_guard_catches_a_verdict_a_tally_and_a_result_and_passes_a_fact():
    assert leads("Why did you revenge trade?") is not None
    assert leads("7 of 9 trades lost.") is not None
    assert leads("You ended the day down.") is not None
    assert leads("Your first trade lost and you traded 8 more times.") is None


def test_no_sentence_the_module_can_write_leads_over_a_thousand_days():
    days = list(all_days())
    assert len(days) >= 1000
    sentences = [s for d in days for s in texts(d)]
    assert len(set(sentences)) >= 10, "the guard read almost nothing"
    bad = {s: leads(s) for s in set(sentences) if leads(s)}
    assert bad == {}


def test_no_day_offers_more_than_three_candidates():
    for d in all_days():
        assert len(dq.questions_for(d)) <= dq.MAX_QUESTIONS, [t["net"] for t in d]


def test_a_day_with_no_trades_asks_nothing():
    assert dq.questions_for([]) == []


def test_a_one_trade_day_asks_nothing_its_card_shows_it():
    assert texts(day("-500")) == []
    assert texts(day("200")) == []
    assert texts(day("-500", lots=[2])) == []


def test_the_tickets_old_example_is_no_longer_asked():
    """ "Your first trade lost and you traded 8 more times": the first card shows it lost, and
    the day's count shows the eight (17932 Q1). That day has no pattern beyond its cards."""
    assert texts(day("-100", *["50"] * 8)) == []


def test_one_more_time_is_singular():
    assert texts(day("50", "-10", "20")) == ["After the day's biggest loss you traded 1 more time."]


def test_a_run_of_losses_is_said():
    assert "You had 3 losing trades in a row." in texts(day("50", "-10", "-20", "-30", "40"))


def test_what_came_after_the_biggest_loss_is_said():
    assert "After the day's biggest loss you traded 2 more times." in texts(
        day("50", "-10", "-90", "20", "30")
    )


def test_a_size_that_went_up_is_said():
    assert "Your size went from 1 lot to 3 lots." in texts(day("-10", "-20", lots=[1, 3]))


TWELVE = ("50", "-50", "-20", "30", "40", "-90", "10", "20", "-5", "60", "-70", "15")


def test_never_more_than_three_candidates():
    # 50 -50 -20 ...: two losses in a row; the biggest loss (-90) is sixth of twelve; sizes 1 to 3.
    sized = day(*TWELVE, lots=[1] * 11 + [3])
    assert [q.key for q in dq.questions_for(sized)] == ["loss_run", "after_biggest_loss", "size_up"]
    assert len(dq.questions_for(sized)) == dq.MAX_QUESTIONS == 3


def test_one_trade_and_twelve_trades_get_different_questions():
    """Gate 1: not a fixed questionnaire. One trade: its card says it all. Twelve: a pattern."""
    assert dq.questions_for(day("-100")) == []
    assert dq.questions_for(day(*TWELVE))


def test_a_days_questions_have_distinct_keys():
    qs = dq.questions_for(day("50", "-10", "-90", "20", "30"))
    assert qs and len({q.key for q in qs}) == len(qs)


# ---------- TICKET-1012: the same guards over the timing sentences ----------


def timed_days():
    """TICKET-1012: days with times, sides and sessions, and his medians, so every timing
    sentence (pace, straight back in, size steps, switching, the last hour) is read too. Starts
    1 to 400 minutes after the open, gaps of 0 to 45 minutes, sides that switch or don't, sizes
    that step or don't, results that alternate or run, NSE and MCX sessions, with and without
    his medians."""
    from datetime import datetime, time, timedelta, timezone

    from services.production.journal.day_timing import session_of

    ist = timezone(timedelta(hours=5, minutes=30))
    sessions = [(time(9, 15), time(15, 30), False), (time(9, 0), time(23, 30), True)]
    sides = [("calls", "calls"), ("calls", "puts"), ("long", "short")]
    results = [("100", "-100"), ("-100", "-100")]
    for opens, closes, mcx in sessions:
        for start in (1, 7, 29, 75, 330, 400):
            for gap in (0, 2, 13, 45):
                for n in (2, 3, 5):
                    for pair in sides:
                        for stepped in (False, True):
                            for nets in results:
                                t0 = datetime(
                                    2026, 3, 2, opens.hour, opens.minute, tzinfo=ist
                                ) + timedelta(minutes=start)
                                trades, t = [], t0
                                for i in range(n):
                                    exit_ = t + timedelta(minutes=4)
                                    session, s_open, s_close = session_of(
                                        "MCX" if mcx else "NSE", t, opens, closes
                                    )
                                    trades.append(
                                        {
                                            "trip_id": f"t{i}",
                                            "net": Decimal(nets[i % 2]),
                                            "lots": (1 + i) if stepped else 1,
                                            "entry": t,
                                            "exit": exit_,
                                            "side": pair[i % 2],
                                            "opens": s_open,
                                            "closes": s_close,
                                            "session": session,
                                        }
                                    )
                                    t = exit_ + timedelta(minutes=gap)
                                for ctx in (None, {"median_gap": 30.0}, {"median_gap": 1.0}):
                                    yield trades, ctx


TIMING_STARTS = (
    "You took ",
    "Your next trade came",
    "You switched",
    "You opened ",
    "Your size went",
)


def _timed_sentences():
    cases = list(timed_days())
    assert len(cases) >= 1000
    sentences = {q.text for d, ctx in cases for q in dq.questions_for(d, context=ctx)}
    new = {s for s in sentences if s.startswith(TIMING_STARTS)}
    assert len(new) > 20, "the guards read almost none of the timing sentences"
    return cases, sentences


def test_no_timing_sentence_leads_over_a_thousand_timed_days():
    _, sentences = _timed_sentences()
    assert {s: leads(s) for s in sentences if leads(s)} == {}


def test_no_timing_sentence_states_the_days_outcome():
    _, sentences = _timed_sentences()
    assert {s: _matches(DAY_OUTCOME, s) for s in sentences if _matches(DAY_OUTCOME, s)} == {}


def test_no_timing_sentence_asks_what_one_card_already_shows():
    _, sentences = _timed_sentences()
    assert {s: _matches(CARD_SHOWS, s) for s in sentences if _matches(CARD_SHOWS, s)} == {}


def test_beside_the_second_loss_line_no_timed_day_offers_a_question():
    """17949 and 17956 over the timed days: no timing sentence restates the run, and beside the
    line no candidate at all is offered."""
    cases, sentences = _timed_sentences()
    assert {
        s: _matches(SECOND_LOSS_RUN, s)
        for s in sentences
        if s.startswith(TIMING_STARTS) and _matches(SECOND_LOSS_RUN, s)
    } == {}
    assert [d for d, ctx in cases if dq.questions_for(d, context=ctx, run_said=True)] == []


def test_a_timed_day_offers_at_most_three_and_no_kind_twice():
    cases, _ = _timed_sentences()
    for d, ctx in cases:
        qs = dq.questions_for(d, context=ctx)
        assert len(qs) <= dq.MAX_QUESTIONS and len({q.key for q in qs}) == len(qs)
