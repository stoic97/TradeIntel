"""TICKET-850: home says nothing about being in development, its result fits its centre, and a
minus stays with its figure.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.production.api import dial
from tests.helpers.scope_home import home_page

CSS = Path("services/production/api/static/css/app.css").read_text()


def centre_class(figure: str, size: str = "phone") -> str:
    view = {
        "kind": "home",
        "items": [
            {"name": n, "figure": "Open", "href": f"/{i}"}
            for i, n in enumerate(("One", "Two", "Three", "Four"))
        ],
        "centre": {"figure": figure, "captionLines": ["your result"]},
    }
    found = re.search(r'class="(scope__centre-figure[^"]*)"', str(dial.scope_dial(view, size)))
    assert found, "the dial has no centre figure"
    return found.group(1)


def test_home_does_not_say_it_is_in_development():
    assert "In development" not in home_page()


@pytest.mark.parametrize(
    ("figure", "expected"),
    [
        ("₹0", "scope__centre-figure"),
        ("₹1,420", "scope__centre-figure"),
        ("−₹1,420", "scope__centre-figure scope__centre-figure--long"),
        ("−₹58,522", "scope__centre-figure scope__centre-figure--long"),
        ("+₹9,99,999", "scope__centre-figure scope__centre-figure--longer"),
        ("−₹1,27,263", "scope__centre-figure scope__centre-figure--longer"),
        ("−₹12,34,567", "scope__centre-figure scope__centre-figure--longest"),
    ],
)
def test_a_longer_result_is_drawn_smaller_so_it_stays_in_the_centre(figure, expected):
    # The desktop dial draws the whole figure; the phone's is short (below).
    assert centre_class(figure, "desktop") == expected


@pytest.mark.parametrize(
    ("figure", "expected"),
    [
        ("−₹1,420", "scope__centre-figure"),  # −₹1.4k
        ("−₹58,522", "scope__centre-figure scope__centre-figure--long"),  # −₹58.5k
        ("−₹12,34,567", "scope__centre-figure scope__centre-figure--long"),  # −₹12.3L
    ],
)
def test_the_phones_short_result_takes_the_size_of_its_short_form(figure, expected):
    assert centre_class(figure) == expected


def test_each_size_has_its_rule_on_both_dials():
    for rule in (
        ".scope__centre-figure--long",
        ".scope__centre-figure--longer",
        ".scope__centre-figure--longest",
        ".scope--desktop .scope__centre-figure--long",
        ".scope--desktop .scope__centre-figure--longer",
        ".scope--desktop .scope__centre-figure--longest",
    ):
        assert rule + " {" in CSS


def test_a_rupee_figure_never_wraps_inside_itself():
    """A minus stays with its figure wherever a rupee figure is drawn with its tone."""
    assert re.search(r"(?m)^\.num--gain, \.num--loss, \.num--plain \{ white-space: nowrap; \}", CSS)


def test_other_numbers_may_still_wrap():
    """Every .num going unbreakable pushed a row of date chips, and a hero reading
    "N of M rows", past the edge of the page."""
    assert not re.search(r"(?m)^\.num \{[^}]*white-space: nowrap", CSS)


def test_two_ranked_lists_stack_where_the_right_hand_column_is_too_narrow_for_them():
    assert re.search(
        r"@media \(max-width: 1365px\) and \(min-width: 1024px\) \{\s*"
        r"\.ranked-lists \{ grid-template-columns: minmax\(0, 1fr\); \}",
        CSS,
    )
