"""Which signed line a refused row's stored reason is: A, B or C (D9, signed by rikk).

The adapters write a refused row's reason as fixed text with values from his file dropped into
quotes. The decision is read from the fixed text only, so no value can steer it. It lives in
the reading layer because the log line written at intake needs it; the page layer re-exports it.
"""

from __future__ import annotations

import re

_QUOTED = re.compile(r"""'[^']*'|"[^"]*\"""")
"""A value from his file, as the adapters write it: in quotes."""

_NOT_TOLD_APART = re.compile(
    r"contract|instrument cannot be identified|expiry|unknown month", re.IGNORECASE
)


_SHARES_HELD_UNSAID = re.compile(r"does not say which were held overnight", re.IGNORECASE)
"""A share's day that can't say which shares were held overnight (``dhan_global``)."""


def which(reason: str | None) -> str:
    """ "C" where a share's day can't say what was held overnight, "A" where the contract could
    not be told apart, otherwise "B". What the adapter quotes from his file is taken out first."""
    fixed = _QUOTED.sub(" ", reason or "")
    if _SHARES_HELD_UNSAID.search(fixed):
        return "C"
    return "A" if _NOT_TOLD_APART.search(fixed) else "B"
