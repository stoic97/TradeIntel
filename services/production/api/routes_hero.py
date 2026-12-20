"""The hero screens, at /scope/hero/<key> (the founder's ruling of 17 Dec 2026, in place of the
unbuilt frame): one route and one template for every screen declared in scope_map.HEROES.

The record is the report's own, under the report's period and book filter, read exactly as the
clock page and Your numbers read it (routes_mirror.load_record), so every figure on a screen is
theirs for the same period and book. Nothing is computed here (heroes.build).

Each screen ends on "Set this as my rule", to Set a rule and back here, under the rules he has
set, counted over his whole record as the Rules page counts them (routes_rules.counted)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from services.production.api import heroes as H
from services.production.api import report_filter as RF
from services.production.api import routes_rules as RR
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api.routes_consent import trader_today
from services.production.api.routes_identity import page
from services.production.api.routes_mirror import is_sample, load_record, reader
from services.production.ctr.intake import outcomes, persist
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.rules import adherence as A

router = APIRouter()


def _earlier(sess, request: Request, imp) -> H.Record | None:
    """The earlier reading's trades under the same filter, for each number's "was". None for
    the sample, for a first reading, and for the same file read again."""
    if is_sample(request):
        return None
    before = persist.earlier_reading(sess, imp)
    if before is None or persist.same_file(sess, imp, before):
        return None
    trader = reader(request, sess)
    trips, _imp = loader.load_for(sess, trader, before)
    chosen = getattr(request.state, "report_chosen", None)
    shown = RF.apply(trips, chosen, None) if chosen is not None else trips
    if not shown:
        return None
    return H.Record(
        shown,
        before,
        SF.record_context(shown, unit=outcomes.unit_of(before.adapter_id)),
        loader.expiries_for(sess, before),
    )


@router.get("/scope/hero/{key}", response_class=HTMLResponse)
def hero_screen(request: Request, key: str):
    if key not in SM.HERO:
        raise HTTPException(status_code=404)  # the Not found page, with its way Home
    early, record = load_record(request)
    if early is not None:
        return early
    trips, imp, context = record
    with make_session(request.app.state.engine) as sess:
        expiries = loader.expiries_for(sess, imp)
        earlier = _earlier(sess, request, imp)
        his = None if is_sample(request) else RR.counted(sess, reader(request, sess))[0]
    hero = SM.HERO[key]
    chapter = SM.chapter(hero.chapter)
    screen = H.build(
        key, H.Record(trips, imp, context, expiries, dict(request.query_params)), earlier
    )
    return page(
        request,
        "scope/hero/frame.html",
        title=hero.screen_title,
        screen=screen,
        back={"href": SM.chapter_href(chapter.number), "title": chapter.name},
        imp=imp,
        rules=_rules_place(request, key, his),
    )


def _rules_place(request: Request, key: str, counts: list[A.Count] | None) -> dict | None:
    """What the rule place draws: the way to Set a rule and back, the rules he has set that are
    current (an earlier one a newer one replaced is on the Rules page), and whether he has just
    saved one here, today. None on the sample, which is no one's to set a rule on."""
    if counts is None:
        return None
    today = trader_today().isoformat()
    return {
        "back": SM.hero_href(key),
        "counts": [c for c in counts if c.replaced_at is None],
        "verdict_at": A.VERDICT_AT,
        "just_set": request.query_params.get("rule") == RR.JUST_SET
        and any(c.rule.applies_from == today and c.rule.applies_to is None for c in counts),
    }
