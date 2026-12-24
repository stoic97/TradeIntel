"""A second pairing of fills into trips, written from docs/product/definitions_v1.md.

Standard library only; nothing shared with the product. Per contract, fills are taken in time
order (a buy before a sell at the same moment: "the buy is taken first"). A fill in the
direction of the open position adds a lot. A fill against it closes lots oldest first, one trip
for each lot it touches, and what is left of it opens the other direction. A fill's exact total
value is spread over the units taken from it in proportion, so the slices add back to the whole.
A position still open at the end is reported open, never closed at a guessed price.

Not done here, and kept out of the cases: the intraday product rule (definitions 1), options held
to expiry, and sold options.

Input: fills as ``contract``, ``ts`` (ISO with offset), ``side`` (BUY or SELL), ``qty``, ``value``.
Output: ``{"trips": [...], "open": [...]}`` with gross to the paisa, half away from zero.
"""

from __future__ import annotations

from datetime import datetime
from fractions import Fraction


def _paisa(value: Fraction) -> str:
    half = Fraction(1, 2) if value >= 0 else Fraction(-1, 2)
    hundredths = int(value * 100 + half)
    sign = "-" if hundredths < 0 else ""
    hundredths = abs(hundredths)
    return f"{sign}{hundredths // 100}.{hundredths % 100:02d}"


def totals(raw_fills: list[dict]) -> dict:
    """Per contract, exactly: the gross of every closed unit (to the paisa), the units closed,
    and what is left open. Independent of how closes are cut into trips."""
    out = {}
    paired = pair(raw_fills, exact=True)
    for contract, (gross, closed) in paired["by_contract"].items():
        out[contract] = {"gross": _paisa(gross), "closed": closed}
    return {"contracts": out, "open": paired["open"]}


def order(trip: dict) -> tuple:
    return (trip["exit"], trip["contract"], trip["entry"], trip["qty"])


def pair(raw_fills: list[dict], exact: bool = False) -> dict:
    by_contract: dict[str, list[dict]] = {}
    for fill in raw_fills:
        by_contract.setdefault(fill["contract"], []).append(fill)
    trips, still_open, by_contract_gross = [], [], {}
    for contract, fills in sorted(by_contract.items()):
        fills = sorted(fills, key=lambda f: (datetime.fromisoformat(f["ts"]), f["side"] != "BUY"))
        gross_sum, closed_units = Fraction(0), 0
        lots: list[dict] = []  # oldest first: {"ts", "left", "per_unit"} all one direction
        direction = None
        for fill in fills:
            side = "LONG" if fill["side"] == "BUY" else "SHORT"
            per_unit = Fraction(fill["value"]) / fill["qty"]
            left = fill["qty"]
            if lots and side != direction:
                while left and lots:
                    lot = lots[0]
                    taken = min(left, lot["left"])
                    # The buy side is the long entry or the long exit; gross is sells less buys.
                    entry_value, exit_value = lot["per_unit"] * taken, per_unit * taken
                    gross = (
                        exit_value - entry_value
                        if direction == "LONG"
                        else entry_value - exit_value
                    )
                    gross_sum += gross
                    closed_units += taken
                    trips.append(
                        {
                            "contract": contract,
                            "entry": lot["ts"],
                            "exit": fill["ts"],
                            "qty": taken,
                            "direction": direction,
                            "gross": _paisa(gross),
                        }
                    )
                    lot["left"] -= taken
                    left -= taken
                    if not lot["left"]:
                        lots.pop(0)
            if left:
                if not lots:
                    direction = side
                lots.append({"ts": fill["ts"], "left": left, "per_unit": per_unit})
        by_contract_gross[contract] = (gross_sum, closed_units)
        if lots:
            still_open.append(
                {
                    "contract": contract,
                    "qty": sum(lot["left"] for lot in lots),
                    "direction": direction,
                }
            )
    if exact:
        return {"by_contract": by_contract_gross, "open": still_open}
    return {"trips": sorted(trips, key=order), "open": still_open}
