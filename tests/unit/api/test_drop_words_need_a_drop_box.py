"""TICKET-1320: words that are true of the page they stand on.

1. The door says "We never ask for your broker password." A connection takes an app key and
   secret or a token made from his own sign-in, never his password, so "login" was not exact.
2. A guide tells him to drop files only where step 2 shows a drop box. For a broker Scope can't
   read yet, the steps that say "drop" are left off, a step that ends by saying it loses that
   clause, and the last line says what to keep instead.

The words are typed from the D9 request (comment 18660), signed in comment 18662, not read back
from the code.
"""

from __future__ import annotations

import re
from html import unescape

import pytest

from services.production.api import brokers, door

DOOR_LINE = "We never ask for your broker password."
KEEP = "Keep these files. Once Scope reads files from {name}, you can add them all at once."
SAHI_STEP = "Save the Excel files from the email."


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def tab(client, key: str, name: str | None = None) -> str:
    query = f"broker={key}" + (f"&name={name}" if name else "")
    page = client.get(f"/upload?{query}")
    assert page.status_code == 200
    return page.text


def has_drop_box(html: str) -> bool:
    return re.search(r'<input[^>]*class="[^"]*upload__input[^"]*"', html) is not None


# ---------- gate 1: the door ----------


def test_the_door_says_password_not_login(client):
    client.cookies.clear()
    text = said(client.get("/").text)
    assert DOOR_LINE in text
    assert "broker login" not in text
    assert DOOR_LINE in door.LINES


# ---------- gates 2 and 3: drop words only where there is a drop box ----------

KEYS = [b.key for b in brokers.BROKERS]


@pytest.mark.parametrize("key", KEYS)
def test_a_guide_says_drop_only_where_the_page_has_a_drop_box(client, key):
    html = tab(client, key)
    text = said(main_of(html)).lower()
    if has_drop_box(html):
        return
    assert "drop" not in text, key


def test_another_broker_has_no_drop_words_either(client):
    html = tab(client, "other", "Hill Securities")
    assert not has_drop_box(html)
    text = said(main_of(html))
    assert "drop" not in text.lower()
    assert KEEP.format(name="Hill Securities") in text


@pytest.mark.parametrize("key", [b.key for b in brokers.BROKERS if not b.reader and b.steps])
def test_an_unread_broker_ends_with_what_to_keep(client, key):
    name = brokers.BY_KEY[key].name
    assert KEEP.format(name=name) in said(main_of(tab(client, key)))


def test_a_step_that_ends_by_dropping_keeps_the_rest_of_it(client):
    if brokers.BY_KEY["sahi"].reader:
        pytest.skip("Sahi is read now, so its step keeps the drop clause")
    assert SAHI_STEP in said(main_of(tab(client, "sahi")))


@pytest.mark.parametrize("key", [b.key for b in brokers.BROKERS if b.reader and b.steps])
def test_a_broker_scope_reads_keeps_its_drop_steps(client, key):
    html = tab(client, key)
    assert has_drop_box(html)
    assert list(brokers.BY_KEY[key].steps)[-1] in said(main_of(html))
    assert brokers.GUIDE_LAST_LINE in said(main_of(html))
