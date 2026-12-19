"""``GET /mirror/all-brokers``: one review across every broker he has, from the chip's Manage menu.

The page formats; it works nothing out (``all_brokers.build``). Each broker's own review is not
touched: this page is an addition beside it. With fewer than two brokers' records there is
nothing to put together, so it sends him to his own review.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api import all_brokers
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page
from services.production.api.routes_mirror import record_not_ready
from services.production.ctr.profiles import registry as profiles
from services.production.db.session import make_session
from services.production.mirror import across_brokers as ab
from services.production.mirror import loader

router = APIRouter()


@router.get(all_brokers.PATH, response_class=HTMLResponse)
def all_my_brokers(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        try:
            records = all_brokers.records_for(sess, trader)
        except (profiles.UnknownInstrument, loader.MisdeclaredQuantityUnit) as exc:
            return record_not_ready(request, exc)
        unit = all_brokers.unit_for(sess, trader)
    if sum(1 for r in records if r.trips) < 2:
        return RedirectResponse("/mirror", status_code=303)
    return page(
        request,
        "all_brokers.html",
        title=ab.ALL_BROKERS,
        review=all_brokers.build(records),
        record_unit=unit,
    )
