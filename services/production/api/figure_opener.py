"""Every card says how its figures are worked, and the trader can check them himself.

A card's "How it's worked ›" opener (templates/_fx.html) shows each figure's formula in plain
words, the rows it counts and its rounding, read from the figure registry
(``mirror/figure_registry.py``) and never typed again here. Inside it, "Check it yourself ›"
downloads one CSV for one figure: exactly the rows it counts, the fields its formula reads, and a
header block that names the figure, its formula in plain words and in PlusEV notation, its rows,
its rounding, the Scope version, the import and the figure Scope printed. Working the formula
over the rows gives the printed figure, in any spreadsheet or tool the trader trusts.

Read-only, and the signed-in trader's own trades only: the file is built from his record as his
pages load it, the whole record. A report page filtered to a period or a book prints figures of
fewer trades, so it offers no file (``filtered``). No internal id but the import's is written, and
nothing in the file or the opener tells him to send it anywhere.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from services.production.api import formatting
from services.production.api import home_progress as HP
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader
from services.production.ctr.adapters import units
from services.production.ctr.intake import outcomes
from services.production.ctr.profiles import registry as profiles
from services.production.db.session import make_session
from services.production.mirror import figure_registry as FR
from services.production.mirror import loader
from services.production.mirror import metrics as mx

router = APIRouter()

# New words, for D9 on the ticket.
LABEL = "How it's worked"
PAGE_LABEL = "How this page was worked"
CHECK = "Check it yourself ›"
CHECK_LINE = (
    "Work the formula over the rows below, in any spreadsheet or tool you trust: it gives the "
    "figure Scope printed."
)
WHOLE_RECORD = "Your whole record"


def _rupees(value: Decimal) -> str:
    return str(formatting.to_the_rupee(value))


def _net(trips: list[mx.Trip]) -> str:
    return _rupees(mx.period_result(t.net for t in trips))


def _before(trips: list[mx.Trip]) -> str:
    return _rupees(sum((_gross(t) for t in trips), Decimal(0)))


def _charges(trips: list[mx.Trip]) -> str:
    before = formatting.to_the_rupee(sum((_gross(t) for t in trips), Decimal(0)))
    after = formatting.to_the_rupee(mx.period_result(t.net for t in trips))
    return str(before - after)


def _charges_added(trips: list[mx.Trip]) -> str:
    return _rupees(sum((_gross(t) - t.net for t in trips), Decimal(0)))


def _win_rate(trips: list[mx.Trip]) -> str | None:
    """As Home's Batting average prints it (home_progress.kpis)."""
    k = HP.kpis(trips)
    if k["strike"] is None:
        return None
    return formatting.out_of_a_hundred_beside(k["strike"], k["even"])


PRINTED: dict[str, Callable[[list[mx.Trip]], str | None]] = {
    "net-pnl": _net,
    "before-charges": _before,
    "charges": _charges,
    "money-line-charges": _charges_added,
    "win-rate": _win_rate,
}
"""The figures with a "Check it yourself" file, each as its pages print it from the whole
record; the file holds the rows each counts (every closed trade, or same-day trades only)."""


def _gross(t: mx.Trip) -> Decimal:
    """The registry's ``$gross``: a trade with no charges known has its net."""
    return t.gross if t.gross is not None else t.net


FIELDS: dict[str, Callable[[mx.Trip], Decimal]] = {
    "net": lambda t: t.net,
    "gross": _gross,
    "charges": lambda t: _gross(t) - t.net,
}
"""The registry's row fields this file can write, each read exact from the trade."""


def rows_of(e: FR.Entry, trips: list[mx.Trip]) -> list[mx.Trip]:
    """The rows an entry counts, in the order its formula reads them: as they closed."""
    if e.rows == FR.SAME_DAY_ONLY:
        trips = mx.same_day_trips(trips)
    return sorted(trips, key=lambda t: (t.exit_ts, t.trip_id))


def fields_of(e: FR.Entry) -> list[str]:
    """The fields the entry's formula reads, in the registry's order."""
    return [f for f in FR.FIELDS if f"${f}" in e.formula]


def entry(key: str) -> FR.Entry | None:
    """A figure's registry entry, or None for a figure the registry has not written yet. The
    registry's words speak of trades, so a record counted in contract-days gets none of them
    (and no file) until it says them in that unit."""
    if not units.current().single_trades:
        return None
    return next((e for e in FR.ENTRIES if e.key == key), None)


TILES_AT = "home/_numbers.html"
"""Where Home's Know your numbers prints its tiles: an entry with a tile is printed there, though
a ratio's tile writes its figure through no filter the registry's list of places reads."""


def _printed_at(e: FR.Entry) -> set[str]:
    return {p.split(": ", 1)[0] for p in e.printed_at} | ({TILES_AT} if e.tiles else set())


def printed_in(*templates: str) -> list[FR.Entry]:
    """The entries these templates print, each once, in the registry's order, read from each
    entry's own list of the places it is printed (and its tiles): a card's opener explains every
    registered figure its card prints."""
    return [e for e in FR.ENTRIES if _printed_at(e) & set(templates) and entry(e.key)]


def has_file(key: str) -> bool:
    e = entry(key)
    return e is not None and key in PRINTED and all(f in FIELDS for f in fields_of(e))


def as_text(value: str) -> str:
    """A text cell as text: one starting =, +, - or @ would run as a formula in a spreadsheet."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def write(e: FR.Entry, trips: list[mx.Trip], imp, trades_are: str) -> str:
    """The file: the header block, a blank line, then one row per trade the figure counts."""
    rows = rows_of(e, trips)
    fields = fields_of(e)
    out = io.StringIO()
    c = csv.writer(out)
    for line in (
        ["# Figure", e.name],
        ["# How it's worked", e.plain],
        [f"# Formula ({FR.NOTATION_LABEL})", e.notation],
        ["# Rows", e.rows],
        ["# Trades", trades_are],
        ["# Rounding", e.rounding],
        ["# Scope printed", PRINTED[e.key](trips) or "—"],
        ["# Check", CHECK_LINE],
        ["# Scope version", imp.code_version],
        ["# Import", imp.id],
        [],
        ["opened", "closed", "symbol", "held_past_day", *fields],
    ):
        c.writerow(line)
    for t in rows:
        c.writerow(
            [
                t.entry_ts.isoformat(timespec="seconds"),
                t.exit_ts.isoformat(timespec="seconds"),
                as_text(t.symbol),
                "no" if t.closed_same_day else "yes",
                *(FIELDS[f](t) for f in fields),
            ]
        )
    return out.getvalue()


@router.get("/check/{key}.csv")
def check_csv(request: Request, key: str):
    e = entry(key)
    if e is None or not has_file(key):
        raise HTTPException(404)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        try:
            trips, imp = loader.load_for(sess, trader)
        except (profiles.UnknownInstrument, loader.MisdeclaredQuantityUnit):
            raise HTTPException(404) from None  # the record his pages can't read yet either
        if not trips or imp is None or not outcomes.unit_of(imp).single_trades:
            raise HTTPException(404)  # no record, or one counted in contract-days (see entry)
        body = write(e, trips, imp, WHOLE_RECORD)
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="scope-{key}.csv"',
            "Cache-Control": "no-store",
        },
    )


def filtered(request) -> bool:
    """Whether the page shows less than the whole record (report_filter): its figures are then
    not the file's, so it offers no file."""
    chosen = getattr(request.state, "report_chosen", None)
    return bool(chosen is not None and chosen.active)


def register(env) -> None:
    env.globals["fx_entry"] = entry
    env.globals["fx_in"] = printed_in
    env.globals["fx_csv"] = frozenset(k for k in PRINTED if has_file(k))
    env.globals["fx_label"] = LABEL
    env.globals["fx_page_label"] = PAGE_LABEL
    env.globals["fx_check"] = CHECK
    env.globals["fx_filtered"] = filtered
