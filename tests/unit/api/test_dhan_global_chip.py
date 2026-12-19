"""Review of 19 Dec: a record read from Dhan's Global Transactions file showed no header chip, because
the chip's map from file reader to broker did not know this reader. The chip names Dhan for it."""

from __future__ import annotations

from services.production.api import broker_chip as BC
from services.production.ctr.adapters import dhan_global


def test_a_record_from_the_global_transactions_file_is_dhans_in_the_chip():
    assert BC.ADAPTER_BROKER[dhan_global.FORMAT_ID] == "dhan"
