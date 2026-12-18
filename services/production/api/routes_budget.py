"""The risk budget declaration (PRD 5.5).

Two questions, and the second is the one most products would skip: not just how much
he is willing to lose on a trade, but whether that has been his number for the whole
history he uploaded. A budget without an effective date tells you nothing about the
trades it is meant to divide.

Three refusals, each protecting a number a trader will later read:

**A percentage without the capital amount.** A percentage of nothing has no rupee
value, and every trip measured against it would be silently wrong rather than
visibly missing.

**A future effective date.** A budget for trades he has not taken says nothing about
the history he uploaded.

**Zero or less.** Not a budget, and a denominator of zero is not a number.

Declarations are never edited. A new number is a new row, so October's trips keep
October's -- the lookup is by the declaration in force at each trip's entry. The same
number told again (a second press, a double submit) is not a new number: when the
number, unit, capital and from-date all equal his latest declaration, nothing is added.
Rows already stored are never merged or removed.

Once there is a number, this page says how many of his trades lost more than it
(TICKET-831). metrics.py decides that count and the risk fact reads the same function.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from services.production.accounts import day_limit as dl
from services.production.api import scope_map as SM
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.charges import record as charge_record
from services.production.ctr.profiles import registry as profiles
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.mirror import metrics as mx

router = APIRouter()

TRADER_ZONE = ZoneInfo("Asia/Kolkata")
"""The zone a declaration's 'today' is read in.

_today() would use the SERVER's zone, so a trader declaring at 01:00 IST on a
UTC server would have his declaration dated yesterday -- and a declaration dated
yesterday is marked retrospective when it is not. v1 launches in India; a trader
abroad gets his instrument profile's zone when TD-026 is closed.
"""


def _today() -> date:
    return datetime.now(TRADER_ZONE).date()


def _history(sess, trader: m.Trader) -> list[m.RiskBudgetDeclaration]:
    return list(
        sess.scalars(
            select(m.RiskBudgetDeclaration)
            .where(m.RiskBudgetDeclaration.trader_id == trader.id)
            .order_by(
                m.RiskBudgetDeclaration.effective_from.desc(), m.RiskBudgetDeclaration.id.desc()
            )
        ).all()
    )


def _past_number(sess, trader: m.Trader) -> dict:
    """The count, once there is a number and a file to count from, and that file's import.

    A file the record cannot be read from leaves no count, not a broken form: the Mirror
    says what is wrong with the file.
    """
    nothing = {"past_number": None, "imp": None}
    if not _history(sess, trader):
        return nothing
    try:
        trips, imp = loader.load_for(sess, trader)
    except (profiles.UnknownInstrument, loader.MisdeclaredQuantityUnit, loader.UnknownAdapter):
        return nothing
    if not trips:
        return nothing
    return {"past_number": mx.trades_past_number(trips), "imp": imp}


def _latest(sess, trader: m.Trader) -> m.RiskBudgetDeclaration | None:
    """The declaration he told us most recently, whatever date it runs from."""
    return sess.scalars(
        select(m.RiskBudgetDeclaration)
        .where(m.RiskBudgetDeclaration.trader_id == trader.id)
        .order_by(m.RiskBudgetDeclaration.declared_at.desc(), m.RiskBudgetDeclaration.id.desc())
        .limit(1)
    ).first()


def _repeats(
    latest: m.RiskBudgetDeclaration | None,
    amount: Decimal,
    unit: str,
    capital: Decimal | None,
    effective_from: str,
) -> bool:
    """Whether this is his latest declaration told again: all four the same.

    Numbers compare as numbers, so 3000 and 3000.00 are the same number.
    """
    return latest is not None and (
        latest.value == amount
        and latest.unit == unit
        and latest.capital_amount == capital
        and latest.effective_from == effective_from
    )


def _day_limit_view(sess, trader: m.Trader) -> dict:
    """The day limit's declarations and the three counts they give on his trades (TICKET-974).

    mx.day_limit_counts decides every figure. With no limit declared there are no counts, and a
    file that cannot be read leaves none either: the Mirror says what is wrong with the file.
    """
    declared = dl.for_trader(sess, trader)
    view: dict[str, Any] = {
        "day_limits": list(reversed(declared)),
        "day_limit_counts": None,
        "day_limit_from": (
            max(declared, key=lambda d: (d.declared_at, d.id)).effective_from if declared else None
        ),
    }
    if not declared:
        return view
    try:
        trips, imp = loader.load_for(sess, trader)
    except (profiles.UnknownInstrument, loader.MisdeclaredQuantityUnit, loader.UnknownAdapter):
        return view
    counts = mx.day_limit_counts(trips)
    view["day_limit_counts"] = counts
    view["day_limit_days_since"] = mx.trading_days_since(trips, view["day_limit_from"])
    # Whether the file's figures are gross, as the page's other losses are told (definitions 2).
    # The gross wording retires where charges were calculated, as on the page's other losses.
    view["day_limit_gross"] = (
        imp is not None and not imp.fees_available and not charge_record.calculated(sess, imp)
    )
    # Each counted figure opens the trades it adds up, decided here from the counts themselves.
    view["day_limit_opens"] = {
        "days": SM.see_all_href("risk", limit="days") if counts.day_ids else None,
        "after": SM.see_all_href("risk", limit="after") if counts.after_ids else None,
    }
    return view


def _latest_capital(declarations: list[m.RiskBudgetDeclaration]) -> Decimal | None:
    """The capital most recently told to us, whatever its number's unit, for the form to show."""
    told = [d for d in declarations if d.capital_amount is not None]
    return max(told, key=lambda d: d.id).capital_amount if told else None


def _typed_capital(raw: str | None) -> Decimal | None:
    """The capital as a number above zero, or None if it is blank or isn't one."""
    try:
        capital = Decimal(raw) if raw else None
    except (InvalidOperation, TypeError):
        return None
    return capital if capital is not None and capital.is_finite() and capital > 0 else None


def _default_from(sess, trader: m.Trader) -> str:
    """Where the date starts: the first day he uploaded, today if there is none.

    Starting at today would date the number after every trade in the history, so it
    would apply to none of them and nothing would say so.
    """
    return loader.first_trading_day(sess, trader) or _today().isoformat()


def _loss_sizes(sess, trader: m.Trader):
    """The trader's losses by size, or nothing if there is no history to read yet."""
    try:
        trips, _ = loader.load_for(sess, trader)
    except profiles.UnknownInstrument:
        return None
    return mx.loss_sizes(mx.same_day_trips(trips))


def _strip(losses: list[Decimal], amount: Decimal | None) -> dict | None:
    """The slider's scale: one tick per same-day loss, nothing to his biggest (TICKET-907).

    It rests at his biggest loss, past which no trade went, rather than anywhere that could
    read as a number put to him.
    """
    if not losses:
        return None
    top = max(1, int(losses[-1].to_integral_value(rounding=ROUND_CEILING)))
    step = max(1, top // 100)
    return {
        "top": top,
        "step": step,
        "value": min(int(amount), top) if amount else top,
        "ticks": [f"{min(loss / top * 100, Decimal('99.4')):.2f}" for loss in losses],
    }


def _history_reads(sess, trader: m.Trader, against: str | None) -> dict:
    """His own history against a number he is trying, and against his capital (TICKET-907).

    Every figure is his, from the trades loaded; metrics.py decides each one. Nothing here
    suggests a number: with none typed, the count is not shown at all. A number that is not
    one above zero reads as none, the capital field's own rule.
    """
    nothing: dict[str, Any] = {"against": None, "points": [], "strip": None, "shares": None}
    try:
        trips, _ = loader.load_for(sess, trader)
    except (profiles.UnknownInstrument, loader.MisdeclaredQuantityUnit, loader.UnknownAdapter):
        return nothing
    if not trips:
        return nothing
    amount = _typed_capital(against)
    losses = sorted(-t.net for t in mx.same_day_trips(trips) if t.is_loss)
    return {
        "against": mx.past_amount(trips, amount) if amount else None,
        "points": mx.points_per_lot(trips, amount) if amount else [],
        "strip": _strip(losses, amount),
        "shares": mx.capital_shares(trips, _latest_capital(_history(sess, trader))),
    }


@router.get("/budget/against", response_class=HTMLResponse)
def budget_against(request: Request, against: str | None = None):
    """The slider's read: the words /budget?against= prints, without the page (TICKET-907).

    Only htmx asks for the bare read; it says so with HX-Request. Typed or reloaded, the address
    is the page itself, with its way Home (TICKET-860).
    """
    if request.headers.get("HX-Request") != "true":
        query = f"?{urlencode({'against': against})}" if against else ""
        return RedirectResponse(f"/budget{query}", status_code=303)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        return page(request, "_against.html", **_history_reads(sess, trader, against))


@router.get("/budget", response_class=HTMLResponse)
def budget_form(request: Request, against: str | None = None):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        return page(
            request,
            "budget.html",
            title="What you risk",
            **_past_number(sess, trader),
            declarations=_history(sess, trader),
            today=_today().isoformat(),
            default_from=_default_from(sess, trader),
            capital=_latest_capital(_history(sess, trader)),
            sizes=_loss_sizes(sess, trader),
            **_day_limit_view(sess, trader),
            **_history_reads(sess, trader, against),
        )


@router.post("/budget")
def budget_submit(
    request: Request,
    value: str = Form(...),
    unit: str = Form(...),
    effective_from: str = Form(...),
    capital_amount: str = Form(None),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)

        def refuse(message: str) -> HTMLResponse:
            return page(
                request,
                "budget.html",
                status_code=400,
                title="What you risk",
                error=message,
                **_past_number(sess, trader),
                declarations=_history(sess, trader),
                today=_today().isoformat(),
                default_from=_default_from(sess, trader),
                capital=_latest_capital(_history(sess, trader)),
                sizes=_loss_sizes(sess, trader),
                **_day_limit_view(sess, trader),
                **_history_reads(sess, trader, None),
            )

        try:
            amount = Decimal(value)
        except (InvalidOperation, TypeError):
            return refuse("That is not a number.")
        if amount <= 0:
            return refuse("A budget has to be more than zero.")

        if unit not in ("INR", "PCT"):
            return refuse("Choose rupees or a percentage of your capital.")

        capital = _typed_capital(capital_amount)
        if capital is None and unit == "PCT":
            return refuse(
                "A percentage needs your trading capital in rupees — without it "
                "there is no rupee figure to measure a trade against."
            )
        if capital is None and capital_amount:
            return refuse("Your trading capital has to be a number above zero, in rupees.")

        try:
            effective = date.fromisoformat(effective_from)
        except ValueError:
            return refuse("That is not a date.")
        if effective > _today():
            return refuse(
                "That date is in the future. This is about the trades you have already taken."
            )

        if _repeats(_latest(sess, trader), amount, unit, capital, effective.isoformat()):
            # Already told: the page shows it once, and the earlier line stands as it was.
            return RedirectResponse("/budget", status_code=303)

        sess.add(
            m.RiskBudgetDeclaration(
                trader_id=trader.id,
                value=amount,
                unit=unit,
                capital_amount=capital,
                effective_from=effective.isoformat(),
                declared_at=datetime.now(UTC),
                retrospective=effective < _today(),
            )
        )
        sess.commit()
    # The one number comes straight after the reveal (TR-008). Recorded, it lands back
    # here to show what it counts (TICKET-831), and the page links on to the Scope.
    return RedirectResponse("/budget", status_code=303)


@router.post("/budget/day-limit")
def day_limit_submit(
    request: Request,
    value: str = Form(""),
    csrf_token: str = Form(None),
):
    """Declare a day limit (TICKET-974).

    The form carries no date, and one sent anyway is not read: a day limit counts from the day
    it was declared, in India, never from an earlier one. A new limit is a new row.
    """
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        amount = _typed_capital(value)
        if amount is None:
            return page(
                request,
                "budget.html",
                status_code=400,
                title="What you risk",
                day_limit_error="A day limit has to be a number above zero, in rupees.",
                **_past_number(sess, trader),
                declarations=_history(sess, trader),
                today=_today().isoformat(),
                default_from=_default_from(sess, trader),
                capital=_latest_capital(_history(sess, trader)),
                sizes=_loss_sizes(sess, trader),
                **_day_limit_view(sess, trader),
                **_history_reads(sess, trader, None),
            )
        declared_at = datetime.now(UTC)
        sess.add(
            m.DayLimitDeclaration(
                trader_id=trader.id,
                value=amount,
                effective_from=dl.counted_from(declared_at),
                declared_at=declared_at,
            )
        )
        sess.commit()
    return RedirectResponse("/budget", status_code=303)
