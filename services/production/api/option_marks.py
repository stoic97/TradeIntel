"""Each single option's place in the chain, read for one record.

What the page needs that the record's trades don't carry: the contract's expiry (read from the
rows the import kept, as the trade list reads it), the underlying each trade is measured against
(the trip's stored exchange and symbol, through the price layer's mapping), and the underlying's
price when the trade was opened (the minute's bar, else that day's official close). Read only for
"Your strikes and expiries" and its trade list: parsing the rows on every page would be waste.

The rules for placing a trade are ``mirror.option_chain``'s; this module only gathers its inputs.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.production.api import market_chart
from services.production.ctr.intake import persist
from services.production.db import models as m
from services.production.mirror import loader
from services.production.mirror import metrics as mx
from services.production.mirror import option_chain as oc
from services.production.prices import layer

IST = ZoneInfo("Asia/Kolkata")


def _minute(t: mx.Trip, line: mx.TradeLine):
    opened = line.entry_ts or t.entry_ts
    return opened.astimezone(IST).replace(tzinfo=None, second=0, microsecond=0)


def load(
    sess: Session, imp: m.Import | None, trips: list[mx.Trip], prices: layer.Prices | None = None
) -> dict[str, oc.Mark]:
    """A mark for every single option in ``trips``; a trade it can't place keeps a mark with
    what it could read (its kind, its days to expiry) and no cell."""
    options = [(t, line) for t in trips if (line := oc.single_option(t)) is not None]
    if imp is None or not options:
        return {}
    prices = prices or market_chart.prices()
    expiries = loader.expiries_for(sess, imp)
    stored: dict[str, tuple[str | None, str | None]] = {}
    for trip_id, position_id, exchange, symbol in sess.execute(
        select(m.Trip.trip_id, m.Trip.position_id, m.Trip.exchange, m.Trip.symbol).where(
            m.Trip.import_id == imp.id
        )
    ):
        stored.setdefault(position_id or trip_id, (exchange, symbol))

    def underlying_of(t: mx.Trip) -> str | None:
        exchange, symbol = stored.get(t.trip_id, (None, None))
        return prices.underlying_of(exchange, symbol) if exchange and symbol else None

    under = {t.trip_id: underlying_of(t) for t, _ in options}
    strikes: dict[str, set[Decimal]] = {}
    for t, line in options:
        if (u := under[t.trip_id]) and line.strike is not None:
            strikes.setdefault(u, set()).add(line.strike)
    step = oc.steps(strikes)

    price: dict[str, tuple[Decimal, bool]] = {}
    want_close: list[tuple[str, tuple[str, date]]] = []
    for t, line in options:
        u = under[t.trip_id]
        if not u:
            continue
        answer = prices.lookup(u, _minute(t, line))
        if answer.kind is layer.Kind.BAR and answer.bar is not None:
            price[t.trip_id] = (answer.bar.open, False)
        else:
            want_close.append((t.trip_id, (u, date.fromisoformat(t.trading_day))))
    closes = persist.closes_for(sess, [key for _, key in want_close])
    for trip_id, key in want_close:
        if key in closes:
            price[trip_id] = (closes[key], True)

    marks: dict[str, oc.Mark] = {}
    for t, line in options:
        kind = "call" if line.option_type == "CE" else "put"
        expiry = expiries.get(loader.expiry_key(line))
        left = oc.left_bucket(date.fromisoformat(t.trading_day), expiry) if expiry else None
        u = under[t.trip_id]
        money, from_close = None, False
        if u in step and t.trip_id in price and line.strike is not None:
            at, from_close = price[t.trip_id]
            money = oc.moneyness(line.option_type or "", line.strike, at, step[u])
        marks[t.trip_id] = oc.Mark(t.trip_id, kind, money, left, from_close and money is not None)
    return marks
