"""Which signed line a refused row's stored reason is: A or B (D9, signed by rikk).

The adapters write a refused row's reason as fixed text with values from his file dropped into
quotes. The decision is read from the fixed text only, so no value can steer it. It lives in
the reading layer because the log line written at intake needs it; the page layer re-exports it.
"""

from __future__ import annotations

import re

_QUOTED = re.compile(r"""'[^']*'|"[^"]*\"""")
"""A value from his file, as the adapters write it: in quotes."""

_NOT_TOLD_APART = re.compile(r"contract|instrument cannot be identified|expiry|unknown month",
                             re.IGNORECASE)


def which(reason: str | None) -> str:
    """"A" where the contract could not be told apart, otherwise "B". What the adapter quotes
    from his file is taken out first."""
    return "A" if _NOT_TOLD_APART.search(_QUOTED.sub(" ", reason or "")) else "B"
