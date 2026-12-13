"""A gap in Scope's own lot data never reads as his quantity [TICKET-1164].

TICKET-1103 signed one sentence for every MisdeclaredQuantityUnit: "Your file has X in a
quantity that is not a whole number of lots". That is false when the fault is ours: no lot
size in force on the trade's date, a lot size of zero or less, or (TICKET-966) a contract
whose lot the profile cannot name. His quantity is not the problem there.

The loader tells the two apart in one place (``loader.LotDataFault``). The page says, for a
lot-data fault, the sentence signed as D9 on this ticket (rikk, 18032): it names the
instrument, says Scope is missing that instrument's lot size on the date of one of his
trades, and then the existing gap line. It prints no date, quantity or lot size, and never
the exception's text. A real not-whole-lots keeps the 1103 sentence.

Everything here is synthetic: a share option traded 10 units at a time, a profile directory
copied with RELIANCE edited, a constructed profile, and a NIFTY contract older than the
series. Each fault is read on the upload route (the review after a second upload, which
reads both imports) and on Home.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from services.production.ctr.profiles import registry as reg
from services.production.mirror import loader
from tests.helpers.read_again import HEADER, send, words


@pytest.fixture()
def client(client):
    """The signed-in client, but a server error comes back as a 500, as a trader would get it."""
    quiet = TestClient(client.app, raise_server_exceptions=False)
    quiet.cookies.update(client.cookies)
    return quiet


HEADING = "Your record is not ready yet"
OUR_GAP = "This is our gap, not a problem with your file. Nothing has been discarded."
MISSING = ("Scope is missing the lot size for {} on the date of one of your trades, so it "
           "can't read this upload yet.")
QUANTITY = ("Your file has {} in a quantity that is not a whole number of lots, so Scope "
            "can't read this upload yet.")


def _rows(name: str, days: list[str], quantity: int = 10) -> bytes:
    lines = [HEADER]
    for day in days:
        for time, side, value in (("09:30:00", "BUY", 25000), ("10:00:00", "SELL", 26000)):
            lines.append(f"{day},{time},{name},{side},INTRADAY,NSE,Derivative,{quantity},"
                         f"{value / quantity:.2f},{value:.2f},Traded")
    return "\n".join(lines).encode() + b"\n"


RELIANCE = "RELIANCE 26 FEB 2500 CALL"
SHARE_OPTION = _rows(RELIANCE, ["2026-02-02"])
SHARE_OPTION_TWO_DAYS = _rows(RELIANCE, ["2026-02-02", "2026-02-03"])
# A NIFTY contract expiring in July 2020: before the earliest expiry the profile states.
OLD_NIFTY = _rows("NIFTY 23 JUL 10000 CALL", ["2020-07-02"], quantity=75)
OLD_NIFTY_TWO_DAYS = _rows("NIFTY 23 JUL 10000 CALL", ["2020-07-02", "2020-07-03"], quantity=75)


def _heading(text: str) -> str | None:
    found = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.DOTALL)
    return " ".join(found.group(1).split()) if found else None


def _land(response, client):
    return client.get(response.headers["location"]) if response.status_code in (302, 303) else response


# ---------- the faults ----------


def _no_lot_in_force(monkeypatch, tmp_path):
    """RELIANCE's only size starts in 2030: nothing is in force on the trade's day."""
    shutil.copytree(loader.PROFILE_DIR, tmp_path / "profiles")
    edited = tmp_path / "profiles" / "NSE_RELIANCE.yaml"
    text = edited.read_text()
    start = text.index("lot_sizes:")
    edited.write_text(text[:start] + 'lot_sizes:\n  - {units: "500", from: "2030-01-01"}\n')
    monkeypatch.setattr(loader, "PROFILE_DIR", tmp_path / "profiles")


def _lot_of_zero_or_less(monkeypatch, tmp_path):
    """A constructed profile: the shipped files cannot state one, so the guard is reached here."""
    monkeypatch.setattr(reg.InstrumentProfile, "lot_sizes_on", lambda self, day: (Decimal(-7),))


def _nothing_for_the_expiry(monkeypatch, tmp_path):
    """Nothing to change: the NIFTY contract is older than the series the profile states."""


FAULTS = [
    pytest.param(_no_lot_in_force, SHARE_OPTION, SHARE_OPTION_TWO_DAYS, "RELIANCE",
                 ("2026", "Feb", "500", r"\b10\b"), id="no-lot-size-in-force"),
    pytest.param(_lot_of_zero_or_less, SHARE_OPTION, SHARE_OPTION_TWO_DAYS, "RELIANCE",
                 ("2026", "Feb", "-7", r"\b7\b", r"\b10\b"), id="lot-size-of-zero-or-less"),
    pytest.param(_nothing_for_the_expiry, OLD_NIFTY, OLD_NIFTY_TWO_DAYS, "NIFTY",
                 ("2020", "Jul", r"\b75\b", r"\b10000\b"), id="by-expiry-miss"),
]


def _said_of_a_lot_data_fault(response, instrument: str, leaks: tuple[str, ...], where: str):
    assert response.status_code == 200, f"{where}: {response.status_code}"
    assert _heading(response.text) == HEADING, where
    said = words(response.text)
    assert f"{MISSING.format(instrument)} {OUR_GAP}" in said, where
    assert "whole number of lots" not in said, f"{where}: blames his quantity"
    assert "in a quantity" not in said, f"{where}: blames his quantity"
    rest = said.replace(MISSING.format(instrument), "")
    for leaked in ("NSE:", "units of", "at any lot size", "SECRETTEXT", "expiry_", "no_entry"):
        assert leaked not in rest, f"{where}: {leaked}"
    for leaked in leaks:
        assert not re.search(leaked, rest), f"{where}: {leaked}"


@pytest.mark.parametrize(("fault", "first", "second", "instrument", "leaks"), FAULTS)
def test_the_upload_route_says_scope_is_missing_the_lot_size(
        client, monkeypatch, tmp_path, fault, first, second, instrument, leaks):
    """The review after a second upload reads both imports (``_what_moved``)."""
    fault(monkeypatch, tmp_path)
    send(client, first, "first.csv")
    response = send(client, second, "second.csv")
    if issubclass(loader.LotSizeNotReady, reg.UnknownInstrument) and fault is _nothing_for_the_expiry:
        # A named miss is also a gap in the profile, so an upload writes no Journal rather
        # than failing (TICKET-966): the review reads, and the record page is the not-ready one.
        review = _land(response, client)
        assert review.status_code == 200 and "whole number of lots" not in words(review.text)
        _said_of_a_lot_data_fault(client.get("/mirror"), instrument, leaks, "upload, then record")
        return
    _said_of_a_lot_data_fault(_land(response, client), instrument, leaks, "upload")


@pytest.mark.parametrize(("fault", "first", "second", "instrument", "leaks"), FAULTS)
def test_home_says_scope_is_missing_the_lot_size(
        client, monkeypatch, tmp_path, fault, first, second, instrument, leaks):
    fault(monkeypatch, tmp_path)
    send(client, first, "first.csv")
    _said_of_a_lot_data_fault(client.get("/", follow_redirects=True), instrument, leaks, "home")


# ---------- a real not-whole-lots keeps the 1103 sentence ----------


def _said_of_a_quantity(response, where: str):
    assert response.status_code == 200, f"{where}: {response.status_code}"
    assert _heading(response.text) == HEADING, where
    said = words(response.text)
    assert f"{QUANTITY.format('RELIANCE')} {OUR_GAP}" in said, where
    assert "is missing the lot size" not in said, f"{where}: blames our lot data"


def test_a_quantity_no_lot_divides_keeps_its_sentence_on_the_upload_route(client):
    send(client, SHARE_OPTION, "first.csv")
    _said_of_a_quantity(_land(send(client, SHARE_OPTION_TWO_DAYS, "second.csv"), client), "upload")


def test_a_quantity_no_lot_divides_keeps_its_sentence_on_home(client):
    send(client, SHARE_OPTION, "first.csv")
    _said_of_a_quantity(client.get("/", follow_redirects=True), "home")


def test_the_instrument_comes_from_the_field_never_from_the_exceptions_text(client, monkeypatch):
    fault = getattr(loader, "LotDataFault", loader.MisdeclaredQuantityUnit)

    def refuses(*_args, **_kwargs):
        raise fault("SECRETTEXT of 999 on 2026-02-02", instrument="WIDGETOIL")

    monkeypatch.setattr(loader, "load_for", refuses)
    said = words(client.get("/rules").text)
    assert MISSING.format("WIDGETOIL") in said
    assert "SECRETTEXT" not in said and "999" not in said


# ---------- the loader tells the three classes apart, in lots_for ----------

RELIANCE_PROFILE = reg.load_all(loader.PROFILE_DIR)[("NSE", "RELIANCE")]
NIFTY_PROFILE = reg.load_all(loader.PROFILE_DIR)[("NSE", "NIFTY")]


def _is_lot_data_fault(exc: BaseException) -> bool:
    """The one class the loader names for a gap in our lot data."""
    return isinstance(exc, getattr(loader, "LotDataFault", ()))


def _lots_for(profile, quantity: int, on: date, expiry: date | None = None):
    with pytest.raises(loader.MisdeclaredQuantityUnit) as raised:
        loader.lots_for(quantity, profile, "units", on=on, expiry=expiry)
    return raised.value


def test_no_lot_size_in_force_is_a_lot_data_fault_naming_the_instrument():
    late = replace(RELIANCE_PROFILE, lot_sizes=(reg.LotSize(Decimal(500), date(2030, 1, 1), None),))
    fault = _lots_for(late, 10, date(2026, 2, 2))
    assert _is_lot_data_fault(fault)
    assert fault.instrument == "RELIANCE"


def test_a_lot_size_of_zero_or_less_is_a_lot_data_fault_naming_the_instrument():
    broken = replace(RELIANCE_PROFILE, lot_sizes=(), contract_multiplier=Decimal(0))
    fault = _lots_for(broken, 10, date(2026, 2, 2))
    assert _is_lot_data_fault(fault)
    assert fault.instrument == "RELIANCE"


def test_a_by_expiry_miss_is_a_lot_data_fault_naming_the_instrument():
    fault = _lots_for(NIFTY_PROFILE, 75, date(2020, 7, 2), expiry=date(2020, 7, 23))
    assert isinstance(fault, loader.LotSizeNotReady)
    assert _is_lot_data_fault(fault)
    assert fault.instrument == "NIFTY"


def test_a_quantity_no_lot_divides_is_not_a_lot_data_fault():
    fault = _lots_for(RELIANCE_PROFILE, 10, date(2026, 2, 2))
    assert not _is_lot_data_fault(fault)
    assert fault.instrument == "RELIANCE"
