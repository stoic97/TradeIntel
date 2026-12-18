"""TICKET-1293: the fall from a peak is named in desk terms: "Your max drawdown (peak to trough)".

The maths is unchanged. On the desk-terms ticket (comment 18608, signed in 18609) the heading, the
caption, the link and the empty line took the desk name, and the days below the peak are said as
"Time to recover: {n} trading days" once he is back at that peak, or "{n} trading days below that
peak so far" while he is not.
"""

from __future__ import annotations

from services.production.api import scope_facts as SF
from services.production.api import trade_list as TL
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_facts import fact_page
from tests.unit.api.test_deepest_fall import NO_FALL, OPEN, RECOVERED

# The signed words, typed from comment 18608 (signed in 18609).
HEADING = "Your max drawdown (peak to trough)"
CAPTION = "Your running net after charges, trade by trade. The shaded stretch is your max drawdown."
LINK = "See the trades in this drawdown"
NONE = "No drawdown from a peak in this period"


def test_a_recovered_drawdown_says_its_time_to_recover():
    text = readable(fact_page("money", RECOVERED))
    assert HEADING in text and CAPTION in text and LINK in text
    # Recovered: 4 trading days from the day after the peak to the day back at it (by hand).
    assert "Time to recover: 4 trading days" in text
    assert "deepest fall" not in text.lower()


def test_an_open_drawdown_says_the_days_so_far():
    text = readable(fact_page("money", OPEN))
    assert "2 trading days below that peak so far" in text
    assert "Time to recover" not in text


def test_no_drawdown_is_said_plainly():
    assert NONE in readable(fact_page("money", NO_FALL))


def test_the_trade_list_names_the_drawdown():
    got = TL.listing("risk", SF.record_context(RECOVERED), {"fall": "deepest"}, {})
    labels = [c["label"] for f in got["filters"] if f["name"] == "fall" for c in f["choices"]]
    assert labels == ["In your max drawdown"]
