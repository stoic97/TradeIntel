"""TICKET-1265: the legs ``plan_import`` groups into positions are ``ctr_v2`` legs.

``group_positions`` is written for ``ctr_v2``. An upload asks reconstruction for those
(``short_options=True``), but the suite's imitation of older code asks for ``ctr_v1`` trips, and
those were grouped as they came: a position carried v1's risk-source enum where ``Position``
declares v2's. The fixture is made up.
"""

from __future__ import annotations

from pathlib import Path

from services.production.ctr import reconstruct as rc
from services.production.ctr.intake import pipeline as pl
from services.shared.schemas import ctr_v2

CLEAN = Path("data/fixtures/duplicates/clean.csv")


def planned() -> pl.ImportPlan:
    return pl.plan_import(
        CLEAN.read_text(),
        context=pl.ImportContext(trader_id="T01", source_account="A", code_version="legs"),
    )


def test_an_upload_groups_only_v2_legs():
    positions = planned().positions
    assert positions
    for position in positions:
        assert all(type(leg) is ctr_v2.RoundTrip for leg in position.legs)
        assert type(position.risk_unit_source) is ctr_v2.RiskUnitSource


def figures(plan: pl.ImportPlan) -> list[tuple]:
    return [
        (t.trip_id, t.gross_pnl, t.net_pnl, t.risk_unit, t.risk_unit_source) for t in plan.trips
    ]


def test_a_v1_trip_is_converted_before_positions_are_built(monkeypatch):
    built = rc.reconstruct

    def as_v1(fills, **kw):
        return built(fills, **{**kw, "short_options": False})

    usual = figures(planned())
    monkeypatch.setattr(pl.rc, "reconstruct", as_v1)
    plan = planned()

    legs = [leg for position in plan.positions for leg in position.legs]
    assert all(type(leg) is ctr_v2.RoundTrip for leg in legs)
    assert all(type(p.risk_unit_source) is ctr_v2.RiskUnitSource for p in plan.positions)
    # persistence finds a trip's position by the object itself
    assert {id(leg) for leg in legs} == {id(t) for t in plan.trips}
    assert figures(plan) == usual
