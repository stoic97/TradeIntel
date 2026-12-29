"""A made-up Dhan trade-level record of WIDGETOIL option trades, stored with charges worked
from the rate table: the charges pages' tests share it."""

from __future__ import annotations

from decimal import Decimal as D

from sqlalchemy import select

from services.production.ctr.intake import persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session

DHAN = "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
CONTRACT = "WIDGETOIL 17 OCT 6950 CALL"


def trade(day: str, sold: str = "57.00", at: str = "10") -> list[str]:
    value = D(sold) * 100
    return [
        f"{day},{at}:00:00,{CONTRACT},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
        f"{day},{at}:30:00,{CONTRACT},SELL,INTRADAY,MCX,Commodity,100,{sold},{value:.2f},Traded",
    ]


def dhan(*days: str, sold: str = "57.00") -> str:
    rows = [r for d in days for r in trade(d, sold)]
    return "\n".join([DHAN, *rows]) + "\n"


def plan(text: str, charges: pl.ChargesInput | None) -> pl.ImportPlan:
    return pl.plan_import(
        text,
        context=pl.ImportContext(
            trader_id="t", source_account="A", code_version="test", charges=charges
        ),
    )


def store(engine, text: str, charges: pl.ChargesInput | None, sha: str = "a") -> int:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).first()
        imp = persist.write_plan(
            sess,
            trader=trader,
            plan=plan(text, charges),
            raw_sha256=sha * 64,
            original_name="made-up.csv",
            stored_path="x",
            size=len(text),
        )
        sess.commit()
        return imp.id
