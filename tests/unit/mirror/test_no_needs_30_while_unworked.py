"""TICKET-1222: an unworked fact does not give the 30-trade minimum as its reason.

When a fact's figures aren't worked out yet, its box reads "Not worked out yet" with "Its figures
aren't worked out yet."; the line under it ("... measured; this needs 30.") must not be printed,
because the minimum is not the reason. Where the fact is worked out and has too few trades, that
line prints as before. Both states, for the minute before, after you clicked and after you closed,
on made-up stored readings.

The page's own elements are compared: the ``__thin`` paragraphs and the ``result-state`` tag.
"""

from __future__ import annotations

import html
import re
from decimal import Decimal

import pytest

from services.production.mirror import prior_minute as pm
from tests.helpers.scope_chapters import TRIPS
from tests.helpers.scope_facts import fact_page

KEYS = ("before", "after", "after-close")
MEASURED = 10  # under the 30 each of these facts needs
FLAT = (Decimal(0),) + (Decimal(3),) * 30
NO_SERIES = "no price series for this market"


def _too_few() -> dict:
    """The first MEASURED trades have readings; every other trade has a reason."""
    bars, closed = {}, {}
    for i, t in enumerate(TRIPS):
        if i < MEASURED:
            bars[t.trip_id] = {
                "underlying": "NIFTY",
                "reason": None,
                "path": FLAT,
                "short": False,
                "prior": {"d": 1, "x": None, "b": 1, "a": {"30": 1}},
            }
            closed[t.trip_id] = {
                "underlying": "NIFTY",
                "reason": None,
                "after_exit": FLAT,
                "took": Decimal(1),
            }
        else:
            bars[t.trip_id] = {
                "underlying": "NIFTY",
                "reason": NO_SERIES,
                "path": (),
                "short": False,
                "prior": {"d": 1, "x": "no series for the underlying"},
            }
            closed[t.trip_id] = {
                "underlying": "NIFTY",
                "reason": NO_SERIES,
                "after_exit": (),
                "took": None,
            }
    return {"bars": {"trades": bars, "random": {}}, "bars_after_close": closed}


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def _thin(page: str) -> list[str]:
    """The text of every ``..__thin`` paragraph on the page."""
    return [
        _text(m)
        for m in re.findall(
            r'<p class="body (?:before|after|after-close)__thin">.*?</p>', page, flags=re.DOTALL
        )
    ]


def _tag(page: str) -> str:
    """The words on the result-state box's tag."""
    got = re.search(r'class="result-state__tag">(.*?)</span>', page, flags=re.DOTALL)
    assert got, "no result-state box"
    return _text(got.group(1))


def _after_half_unmeasured() -> dict:
    """Every trade has its minute before, none has its 30 minutes after: the minute before is
    worked out and enough, the 30 minutes after is thin."""
    return {
        "bars": {
            "trades": {
                t.trip_id: {
                    "underlying": "NIFTY",
                    "reason": None,
                    "path": (),
                    "short": False,
                    "prior": {
                        "d": 1,
                        "x": None,
                        "b": 1,
                        "a": {"30": pm.Reason.NO_HORIZON_BAR.value},
                    },
                }
                for t in TRIPS
            },
            "random": {},
        }
    }


WORKED = {"before": _after_half_unmeasured(), "after": _too_few(), "after-close": _too_few()}


@pytest.mark.parametrize("key", KEYS)
def test_an_unworked_fact_prints_no_this_needs_line(key):
    page = fact_page(key, stored=None)
    assert _thin(page) == [], key
    assert "this needs" not in _text(page), key


@pytest.mark.parametrize("key", KEYS)
def test_an_unworked_fact_keeps_its_box_and_its_sentence(key):
    page = fact_page(key, stored=None)
    assert _tag(page) == "Not worked out yet", key
    assert "its figures aren't worked out yet" in _text(page).lower(), key


def test_the_minute_before_keeps_its_sentence_in_the_box():
    page = fact_page("before", stored=None)
    assert "Its figures aren't worked out yet." in _text(page)


@pytest.mark.parametrize("key", KEYS)
def test_a_worked_fact_with_too_few_trades_still_prints_the_line(key):
    thin = _thin(fact_page(key, stored=WORKED[key]))
    assert len(thin) >= 1, key
    assert all(
        t.endswith("measured; this needs 30.") or "measured in NIFTY; this needs 30." in t
        for t in thin
    ), thin
