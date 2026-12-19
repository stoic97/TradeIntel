"""TICKET-1265: the legs ``plan_import`` groups into positions are ``ctr_v2`` legs.

``group_positions`` is written for ``ctr_v2``. The pipeline asks reconstruction for those
(``short_options=True``), so an upload builds no v1 trip. Nothing checked it: a v1 trip handed
to that line was grouped without a word, and its position carried v1's risk-source enum where
``Position`` declares v2's. The fixture is made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest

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


def test_a_v1_trip_is_refused_before_positions_are_built(monkeypatch):
    built = rc.reconstruct

    def as_v1(fills, **kw):
        return built(fills, **{**kw, "short_options": False})

    monkeypatch.setattr(pl.rc, "reconstruct", as_v1)
    try:
        plan = planned()
    except TypeError as refused:
        assert "ctr_v2" in str(refused)
        return
    first = plan.positions[0]
    pytest.fail(
        f"v1 trips were grouped into positions: leg {type(first.legs[0]).__module__}, "
        f"risk source {first.risk_unit_source!r} from {type(first.risk_unit_source).__module__}"
    )
