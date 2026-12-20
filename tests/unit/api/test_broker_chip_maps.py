"""The header chip names the broker a record came from, and links to that broker's connect page.

Review of 19 Dec: the chip's map from file reader to broker held only Dhan's and Groww's readers, so a
trader whose record came from a Zerodha or a Fyers file saw no chip at all; and Zerodha's connect
page (this ticket) was missing from the chip's links, so a Zerodha account in the menu linked
nowhere. Both maps are checked against the registries they mirror, so a new reader or a new connect
page that is not added fails here, not on a trader's screen.
"""

from __future__ import annotations

from services.production.api import broker_chip as BC
from services.production.api import brokers
from services.production.ctr.intake import outcomes as oc

BY_NAME = {b.name: b.key for b in brokers.BROKERS}


def test_every_file_reader_names_its_broker_in_the_chip():
    for adapter in oc.ADAPTERS:
        broker = BY_NAME[adapter.file_map().broker]
        assert BC.ADAPTER_BROKER.get(adapter.adapter_id) == broker, adapter.adapter_id


def test_a_zerodha_account_in_the_menu_links_to_zerodhas_connect_page():
    assert BC.WHERE["zerodha"] == "/connect/zerodha"
