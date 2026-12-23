"""TICKET-1009: After you closed is a fact added after the phone dial was sized, so it is off the
phone dial. The chapter page no longer draws a dial at all (only Scope home does), so on chapter 3
it is its card, opening its page, as every fact is.
"""

from __future__ import annotations

import re

import pytest

from services.production.api import scope_map as S
from tests.unit.api import figure_pages as P


@pytest.fixture()
def chapter_three() -> str:
    """Chapter 3 on the demo upload, as a visitor reads it."""
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    app = create_app()
    client = TestClient(app)
    P._sign_up(client, app.state.engine, "visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    return client.get("/mirror/chapter/3").text


def test_after_close_says_it_is_off_the_phone_dial():
    fact = next(f for c in S.CHAPTERS for f in c.facts if f.key == "after-close")
    assert fact.on_phone_dial is False


TITLE = "After you closed"


def test_after_close_is_a_card_on_chapter_three_opening_its_page(chapter_three):
    """The chapter draws no dial, phone or desktop (only Scope home does): its card is the way in."""
    assert "scope__svg" not in chapter_three and "scope__list" not in chapter_three
    card = re.search(
        r'<a class="story-card[^"]*" href="/mirror/fact/after-close[?"][^>]*>.*?</a>',
        chapter_three,
        flags=re.DOTALL,
    )
    assert card and TITLE in card.group(0)
