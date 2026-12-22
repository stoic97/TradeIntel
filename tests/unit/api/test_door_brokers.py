"""TICKET-1374: the door names the brokers Connect offers, in Connect's order.

Ruling (founder, 22 Dec 2026): "The door names the same six brokers as Connect, in Connect's
order. Bug." Gate 1: the door's broker line names the same six brokers as Connect's cards, in
Connect's order (Zerodha, Dhan, Upstox, Groww, Angel One, Fyers today), read from the one broker
list Connect reads, not typed again. Gate 2: adding or removing a card on Connect changes the
door's line with no other edit.

The line keeps its shape, "Brokers: A, B, C, D, E and F.". The upload page's "Works with" is not
the door's line: it names the brokers whose file Scope reads, and stays on that list.
"""

from __future__ import annotations

import dataclasses
import re
from html import unescape

from services.production.api import brokers, door
from services.production.ctr.intake import outcomes
from tests.helpers.read_again import words

TODAY = "Brokers: Zerodha, Dhan, Upstox, Groww, Angel One and Fyers."
OTHER_CARD = "Other broker"


def door_line(client) -> str:
    client.cookies.clear()
    page = client.get("/")
    assert page.status_code == 200
    lines = [words(li) for li in re.findall(r"<li(?:\s[^>]*)?>(.*?)</li>", page.text, re.DOTALL)]
    found = [line for line in lines if line.startswith("Brokers: ")]
    assert len(found) == 1, lines
    return found[0]


def connect_cards(client) -> list[str]:
    page = client.get("/connect")
    assert page.status_code == 200
    names = re.findall(r'<span class="broker-card__name">([^<]*)</span>', page.text)
    return [unescape(n) for n in names if unescape(n) != OTHER_CARD]


def as_sentence(names: list[str]) -> str:
    return f"Brokers: {', '.join(names[:-1])} and {names[-1]}."


# ---------- Gate 1: the same six, in Connect's order ----------


def test_the_door_names_connects_cards_in_connects_order(client):
    cards = connect_cards(client)
    assert door_line(client) == as_sentence(cards)


def test_today_that_is_the_six_brokers_connect_offers(client):
    assert door_line(client) == TODAY


def test_the_doors_line_is_read_from_connects_list(client):
    assert door.LINES[0] == as_sentence([b.name for b in brokers.CARDS])


# ---------- Gate 2: a card added or removed changes the door's line ----------


def _a_card(name: str) -> brokers.Broker:
    return dataclasses.replace(brokers.CARDS[0], key=name.lower(), name=name)


def test_a_card_removed_on_connect_leaves_the_doors_line(monkeypatch):
    kept = brokers.CARDS[:-1]
    monkeypatch.setattr(brokers, "CARDS", kept)
    assert door.broker_line() == as_sentence([b.name for b in kept])
    assert brokers.CARDS[-1].name not in door.broker_line()


def test_a_card_added_on_connect_joins_the_doors_line(monkeypatch):
    added = (*brokers.CARDS, _a_card("Madeup Broking"))
    monkeypatch.setattr(brokers, "CARDS", added)
    assert door.broker_line() == as_sentence([b.name for b in added])
    assert door.broker_line().endswith(" and Madeup Broking.")


def test_the_doors_first_line_is_that_line():
    assert door.LINES[0] == door.broker_line()


# ---------- the upload page's "Works with" stays the readers' list ----------


def test_works_with_still_names_the_brokers_whose_file_scope_reads():
    readers = list(outcomes.readable_brokers())
    assert door.BROKERS == (
        readers[0] if len(readers) == 1 else f"{', '.join(readers[:-1])} and {readers[-1]}"
    )
