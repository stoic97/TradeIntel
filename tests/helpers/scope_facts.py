"""Moved out of tests/unit/api/test_scope_facts.py by TICKET-945, so that no test file imports another."""

from __future__ import annotations

from services.production.api import scope_facts as SF
from services.production.api import scope_map as S
from services.production.ctr.adapters import table
from services.production.ctr.intake import persist
from services.shared.schemas import scope_v1 as s
from tests.helpers.scope_chapters import IMP, TRIPS
from tests.unit.api.templating import template_env

UNREAD = {"excluded": [(3, "A header row repeated mid-file")], "rejected": [], "refused": []}


def set_aside_of(unread: dict) -> persist.SetAside:
    """The "Rows set aside" count as the route counts it, from the rows it lists."""
    own = sum(1 for _, reason in unread["excluded"] if reason == table.NOT_A_TRADE)
    return persist.SetAside(
        unread=len(unread["rejected"]), own_lines=own, repeats=len(unread["excluded"]) - own
    )


def listed_by_kind(unread: dict) -> dict:
    """What the route passes the page: the rows by kind, and "Rows set aside" counted from them."""
    own_rows, repeat_rows = persist.excluded_by_kind(unread["excluded"])
    rest = {k: v for k, v in unread.items() if k != "excluded"}
    return {
        "set_aside": set_aside_of(unread),
        "own_rows": own_rows,
        "repeat_rows": repeat_rows,
        **rest,
    }


ENDING = {"journal_href": "/journals", "changed": None, "answered": False, "answers": {}}


def fact_page(key: str, trips=TRIPS, imp=IMP, unread=UNREAD, stored=None) -> str:
    """What routes_mirror.scope_fact renders, without the app. ``stored`` is what the route reads
    from the database besides the trades (``bars``, ``bars_after_close``); without it no trade has
    a stored reading."""
    ctx = {**SF.record_context(trips), **(stored or {})}
    figs = SF.facts(ctx, imp)
    chapter, index = S.chapter_of(key)
    fact = S.named(key, len(ctx["worst_days"].days))
    return (
        template_env()
        .get_template(f"scope/facts/{key}.html")
        .render(
            title=fact.title,
            body_class="screen__body--fact",
            chapter=chapter,
            index=index,
            number=index + 1,
            fact=fact,
            back_href=S.chapter_href(chapter.number, fact=index + 1),
            f=figs[key],
            facts=figs,
            groups=S.groups(key, ctx),
            imp=imp,
            trading_day_count=len(ctx["days"].counts),
            sources=s.RiskUnitSourceV1,
            **(listed_by_kind(unread) if key == "unread" else {}),
            **({"ending": ENDING} if key == "not-told" else {}),
            **ctx,
        )
    )
