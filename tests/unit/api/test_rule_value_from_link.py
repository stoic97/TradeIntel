"""Set a rule takes the value from its link (TICKET-1365).

Home's "Make this my focus" opens Set a rule with the kind and the number from his own
findings (``/rules/set?kind=most_trades&value=2``). The form opens on that kind with that
value's chip filled in and the cursor on it; he can tap another before saving. A value the
lists don't hold is ignored, and saving is the same rule as before. No new words.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from services.production.api import scope_map as SM
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import chips
from tests.helpers.read_again import words
from tests.helpers.upload import CSRF

# One value per kind, typed from the chips' own lists in chips.py and picked not to be the
# first chip, so "filled in" can't be the first button by accident.
VALUE = {
    "day_down": 5,  # chips (1, 2, 3, 5, 10, 20)
    "most_trades": 2,  # chips (1, 2, 3, 4, 5, 6, 8, 10)
    "losses_in_a_row": 3,  # chips (1, 2, 3)
    "last_hour": 15,  # chips 10..23
    "most_lots": 4,  # chips (1, 2, 3, 4, 5)
    "first_minutes": 30,  # chips (5, 10, 15, 20, 30, 45, 60, 90, 120)
}

AUTOFOCUS = re.compile(r'<button[^>]*\bautofocus\b[^>]*name="value" value="(\d+)"')


def _main(page: str) -> str:
    return page.split("<main", 1)[1]


def _filled(page: str) -> list[str]:
    """The values of the chips the page opens filled in (with the cursor on them)."""
    return AUTOFOCUS.findall(_main(page))


def _token(client) -> str:
    return CSRF.search(client.get("/rules/today").text).group(1)


def _rules(engine) -> list[m.RuleDeclaration]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.RuleDeclaration).order_by(m.RuleDeclaration.id)))


def test_every_checkable_kind_is_covered():
    assert set(VALUE) == set(chips.FACTORS)


def test_a_link_with_kind_and_value_opens_with_the_value_filled_in(client):
    for kind, value in VALUE.items():
        page = client.get(f"/rules/set?kind={kind}&value={value}").text
        assert f'name="factor" value="{kind}"' in page, kind
        assert _filled(page) == [str(value)], kind
        assert page.count("data-prefilled") == 1, kind


def test_factor_and_kind_name_the_same_thing_in_the_link(client):
    by_kind = client.get("/rules/set?kind=most_trades&value=2").text
    by_factor = client.get("/rules/set?factor=most_trades&value=2").text
    assert _filled(by_kind) == _filled(by_factor) == ["2"]


def test_saving_stores_exactly_that_value_and_the_same_rule_as_before(client, engine):
    for kind, value in VALUE.items():
        page = client.get(f"/rules/set?kind={kind}&value={value}").text
        (filled,) = _filled(page)
        r = client.post(
            "/rules/set",
            data={"factor": kind, "value": filled, "csrf_token": _token(client)},
            follow_redirects=False,
        )
        assert r.status_code == 303 and r.headers["location"] == "/rules", kind
    rules = _rules(engine)
    assert [(r.factor, r.value, r.screen, r.applies_to) for r in rules] == [
        (k, v, "standing", None) for k, v in VALUE.items()
    ]
    assert [r.text for r in rules] == [chips.FACTORS[k].words(v) for k, v in VALUE.items()]


def test_he_can_tap_another_value_before_saving(client, engine):
    page = client.get("/rules/set?kind=most_trades&value=2").text
    for v in chips.FACTORS["most_trades"].values:
        assert f'name="value" value="{v}"' in page
    client.post(
        "/rules/set",
        data={"factor": "most_trades", "value": "5", "csrf_token": _token(client)},
    )
    assert [r.value for r in _rules(engine)] == [5]


def test_from_a_hero_screen_the_value_is_filled_in_and_saving_still_goes_back(client, engine):
    back = SM.hero_href("clock")
    page = client.get(f"/rules/set?kind=last_hour&value=15&back={back}").text
    assert _filled(page) == ["15"]
    assert f'name="back" value="{back}"' in page
    r = client.post(
        "/rules/set",
        data={"factor": "last_hour", "value": "15", "back": back, "csrf_token": _token(client)},
        follow_redirects=False,
    )
    assert r.headers["location"].startswith(back)
    assert [(r.value, r.screen) for r in _rules(engine)] == [(15, "clock")]


BAD = (
    "most_trades&value=7",  # not one of the chips
    "most_trades&value=0",
    "most_trades&value=-2",
    "most_trades&value=2.5",
    "most_trades&value=x",
    "most_trades&value=",
    "most_trades&value=%EF%BC%92",  # a full-width two: isdigit() says yes, the chips say no
    "most_lots&value=99",
    "last_hour&value=9",
)


def test_a_bad_value_is_ignored_and_the_form_opens_empty(client, engine):
    for q in BAD:
        page = client.get(f"/rules/set?kind={q}")
        assert page.status_code == 200, q
        kind = q.split("&", 1)[0]
        assert f'name="factor" value="{kind}"' in page.text, q
        assert _filled(page.text) == [] and "data-prefilled" not in page.text, q
    assert _rules(engine) == []


def test_a_value_without_a_kind_or_with_an_unknown_kind_is_ignored(client):
    for q in ("value=2", "kind=nonsense&value=2", "kind=&value=2"):
        page = client.get(f"/rules/set?{q}")
        assert page.status_code == 200, q
        assert _filled(page.text) == [] and "data-prefilled" not in page.text, q


def test_without_a_value_nothing_is_filled_in_as_before(client):
    for path in ("/rules/set", "/rules/set?factor=most_trades", "/rules/set?kind=most_trades"):
        page = client.get(path).text
        assert _filled(page) == [] and "data-prefilled" not in page, path
        assert "autofocus" not in _main(page), path


def test_no_new_words(client):
    for kind, value in VALUE.items():
        with_value = words(client.get(f"/rules/set?kind={kind}&value={value}").text)
        without = words(client.get(f"/rules/set?kind={kind}").text)
        assert with_value == without, kind
