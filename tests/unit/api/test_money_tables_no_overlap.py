"""The two ranked lists on "Where the money came from" never print one over the other.

A layout is only proved in a browser (the ticket's gate 4, done by a person at 1920, 1440 and
1024 px). What a test can pin is the structure that decides it: which column count app.css gives
`.ranked-lists` at each width, and that the markup the phone and the half-width layouts use is
the markup it was. The numbers below are worked by hand from the stylesheets, not read back from
the fix: a trade row's fixed tracks are 82 + 44 + 44 + 66 px with four 6 px gaps (app.css's
`.trade__row` rule, components.css's gap), 260 px before the Result column gets any width; a fact's
evidence column is 520 px (app.css, `.screen__body--fact` grid); two lists with the 32 px gap
(`--space-8`) leave (520 - 32) / 2 = 244 px each, which is 16 px short of the row's fixed part.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.helpers.scope_facts import fact_page

APP = Path("services/production/api/static/css/app.css")
KIT = Path("docs/design/scope-kit/static/css/components.css")
SERVED = Path("services/production/api/static/css/components.css")
ONE = "minmax(0, 1fr)"
TWO = "repeat(2, minmax(0, 1fr))"


def css() -> str:
    return APP.read_text(encoding="utf-8")


def blocks(text: str, depth: int = 0):
    """(media condition or None, rule text) for each rule, in source order."""
    out, i, n = [], 0, len(text)
    while i < n:
        j = text.find("{", i)
        if j < 0:
            break
        head = text[i:j].strip()
        k, d = j + 1, 1
        while d and k < n:
            d += {"{": 1, "}": -1}.get(text[k], 0)
            k += 1
        body = text[j + 1 : k - 1]
        if head.startswith("@media"):
            for _cond, rule in blocks(body):
                out.append((head[len("@media") :].strip(), rule))
        else:
            out.append((None, f"{head} {{{body}}}"))
        i = k
    return out


def applies(cond: str | None, width: int) -> bool:
    if cond is None:
        return True
    lo = re.search(r"min-width: (\d+)px", cond)
    hi = re.search(r"max-width: (\d+)px", cond)
    return (not lo or width >= int(lo[1])) and (not hi or width <= int(hi[1]))


def columns_at(width: int) -> str:
    """What app.css makes of .ranked-lists' columns at this viewport width (last rule wins)."""
    got = None
    for cond, rule in blocks(re.sub(r"/\*.*?\*/", "", css(), flags=re.DOTALL)):
        m = re.fullmatch(
            r"\.ranked-lists \{.*?grid-template-columns: ([^;]+);.*\}", rule, re.DOTALL
        )
        if m and applies(cond, width):
            got = m[1].strip()
    return got


def test_the_lists_are_one_column_wherever_the_evidence_column_is_the_narrow_right_hand_one():
    for width in (1024, 1280, 1365, 1366, 1440, 1536, 1920, 2560):
        assert columns_at(width) == ONE, (width, columns_at(width))


def test_the_phone_and_half_width_layouts_keep_their_columns():
    for width in (390, 430, 600, 899):
        assert columns_at(width) == ONE, width
    for width in (900, 960, 1023):
        assert columns_at(width) == TWO, width


def test_two_lists_do_not_fit_the_evidence_column_but_one_does():
    text = css()
    tracks = re.search(r"\.trades__cols, \.trade__row \{ grid-template-columns: ([^;]+);", text)[1]
    fixed = sum(int(p) for p in re.findall(r"(\d+)px", tracks)) + 4 * 6
    assert fixed == 260
    evidence = int(
        re.search(
            r"\.screen__body--fact \{[^}]*grid-template-columns: minmax\(0, \d+px\) minmax\(0, (\d+)px\)",
            text,
        )[1]
    )
    assert evidence == 520
    two_lists_each = (evidence - 32) // 2
    assert two_lists_each < fixed
    assert evidence - fixed > 0


def test_the_markup_is_still_two_lists_in_one_container():
    """The phone and half-width layouts are the markup they were; only a rule decides the wide one."""
    page = fact_page("money")
    assert page.count('class="ranked-lists"') == 1
    inner = page.split('class="ranked-lists"', 1)[1].split("Ties are listed", 1)[0]
    assert inner.count('<section class="ranked-list">') == 2
    assert inner.count('class="trades__cols"') == 2
    assert inner.count('<ol class="ranked">') == 2
    assert inner.index(">Best five<") < inner.index(">Worst five<")


def test_the_kit_stylesheet_is_served_byte_for_byte():
    assert SERVED.read_bytes() == KIT.read_bytes()
