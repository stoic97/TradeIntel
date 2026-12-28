"""Made-up trades, and a signed-in client whose pages read them in place of its own record."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from services.production.api import routes_mirror as RM
from services.production.api import routes_numbers as RN
from services.production.api import routes_process as RP
from services.production.api import scope_facts as SF
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import DUPES, upload

IST = ZoneInfo("Asia/Kolkata")


def trip(
    tid: str, opened: str, closed: str, net: str, *, lots: int = 1, option: bool = True
) -> mx.Trip:
    """One trade: an option on NIFTY, or else a share."""
    entry = datetime.fromisoformat(opened).replace(tzinfo=IST)
    leave = datetime.fromisoformat(closed).replace(tzinfo=IST)
    symbol, segment = ("NIFTY", "OPT") if option else ("WIDGETCO", "EQ")
    return mx.Trip(
        trip_id=tid,
        symbol=symbol,
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=int((leave - entry).total_seconds()),
        net=Decimal(net),
        lots=lots,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=option,
        lines=(mx.TradeLine(symbol, segment, "Buy", lots, None, None, Decimal(net)),),
    )


def drawn_from(client, monkeypatch, record):
    """Every page reads ``record`` in place of the signed-in trader's own trades."""
    assert upload(client, DUPES / "clean.csv").status_code < 400  # an import to stand on
    real = RM.load_record
    real_load_for = loader.load_for

    def load_record(request):
        early, got = real(request)
        if early is not None:
            return early, got
        _trips, imp, _context = got
        return None, (record, imp, SF.record_context(record))

    def load_for(sess, trader, *more, **kw):  # Home reads the record straight from the loader
        _trips, imp = real_load_for(sess, trader, *more, **kw)
        return record, imp

    for module in (RM, RN, RP):
        monkeypatch.setattr(module, "load_record", load_record)
    monkeypatch.setattr(loader, "load_for", load_for)
    return client
