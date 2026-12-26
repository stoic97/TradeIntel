"""TICKET-1415: wherever Scope says "Delete everything whenever you want", the sentence on backup
copies follows it, word for word as signed on TICKET-1105 (comment 17941); and no page a trader
reads gives backups another number of days.

The signed words are typed here, not read back from door.py, so a change to them turns this red.
The consent text is the one page left out: it is a signed, versioned record, and its version in
force is changed only by a new version (accounts/consent.py).
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from services.production.api import door
from tests.helpers.form_token import token_for
from tests.helpers.read_again import words

PROMISE = "Delete everything whenever you want."
SIGNED = (
    "Delete everything whenever you want. Your record goes from Scope straight away; backup "
    "copies are erased within 29 days."
)
THIRD_PARTY = "No third party receives your file."

PRODUCTION = Path("services/production")
NOT_A_TRADERS_PAGE = {
    "api/cli.py": "the admin's console",
    "accounts/deletion.py": "comments that quote the consent text",
    "accounts/consent.py": "the consent version in force, changed only by a new version",
}
DAYS = re.compile(r"\b(?:backups?|back-ups?)\b[^.]*?\b(\d+) days", re.IGNORECASE)


def _source(path: Path) -> str:
    """A file's text on one line, with a string split over lines joined as Python joins it."""
    text = re.sub(r'"\s*\n\s*f?"', "", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


def _sources() -> dict[str, str]:
    found = {
        p.relative_to(PRODUCTION).as_posix(): _source(p)
        for kind in ("*.py", "*.html", "*.js")
        for p in PRODUCTION.rglob(kind)
    }
    assert set(NOT_A_TRADERS_PAGE) < set(found)
    return found


def _says_it_signed(page: str) -> None:
    text = words(page)
    assert text.count(PROMISE) == 1
    assert f"{THIRD_PARTY} {SIGNED}" in text


def test_the_door_says_the_signed_sentence_after_the_third_party_line(engine):
    from services.production.api.app import create_app

    _says_it_signed(TestClient(create_app()).get("/").text)


def test_the_account_page_says_the_signed_sentence_after_the_third_party_line(client):
    _says_it_signed(client.get("/account").text)


def test_the_words_come_from_the_copy_module_and_are_typed_nowhere_else():
    assert [line for line in door.LINES if PROMISE in line] == [f"{THIRD_PARTY} {SIGNED}"]
    assert [name for name, text in _sources().items() if PROMISE in text] == ["api/door.py"]


def test_the_delete_page_and_its_confirmation_say_29_days(client):
    asked = words(client.get("/account/delete").text)
    assert "they roll off within 29 days." in asked
    done = client.post(
        "/account/delete", data={"understood": "yes", "csrf_token": token_for(client)}
    )
    assert done.status_code == 200
    assert "Backups roll off within 29 days." in words(done.text)
    assert "30 days" not in asked + words(done.text)


def test_no_page_a_trader_reads_gives_backups_another_number_of_days():
    other = {
        name: days
        for name, text in _sources().items()
        if name not in NOT_A_TRADERS_PAGE and (days := set(DAYS.findall(text)) - {"29"})
    }
    assert other == {}
