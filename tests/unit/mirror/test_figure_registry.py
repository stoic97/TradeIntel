"""One written formula per printed figure, in one registry (``mirror/figure_registry.py``).

Gate:
1. The registry holds an entry for every figure Scope prints: its name, its formula, the rows it
   counts (every closed trade, or same-day trades only), its unit and its rounding. A page that
   prints a figure with no entry fails here.
2. Each formula is written in qlib's expression operators, as ``qlib/data/ops.py`` names them at
   the commit the registry pins. An operator qlib lacks is marked as Scope's and defined in one
   line. Nothing is imported from qlib.

"Prints a figure" is read from the templates: every ``{{ ... }}`` that writes a value through a
figure filter (``rupees``, ``count``, ``out_of_a_hundred`` and the rest) is one place a figure is
printed, named ``template: expression``. A place an entry has not claimed yet is listed in
``figure_registry_unwritten.txt``, which may only shrink. Home's Know your numbers prints every
tile through one place, so its tiles are checked by label as well.
"""

from __future__ import annotations

import ast
import re
from decimal import Decimal
from pathlib import Path

from services.production.api import home_numbers
from services.production.charges import waterfall as W
from services.production.mirror import figure_registry as FR
from tests.helpers.back_in_b1 import trip

ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = ROOT / "services/production/api/templates"
UNWRITTEN = Path(__file__).with_name("figure_registry_unwritten.txt")

UNWRITTEN_AT_MOST = 722
"""The places still without an entry. It only ever comes down: an entry that claims a place takes
its line out of the file, and this number down with it. (720 plus the two counts of contract-days
left out that main's mixed-record Home, 1495, added after the list was written.)"""

UNWRITTEN_TILES = frozenset(
    {
        "Total trades",
        "Volume",
        "Trading days",
        # Gross P&L and Charges move to the charges page's rule (Before and After each rounded
        # once, the charges their difference) when the change that makes them agree merges.
        "Gross P&L",
        "Charges",
        "Best trade",
        "Worst trade",
        "Biggest drop",
        "Win/loss ratio",
        "Average loss",
        "Profit factor",
        "In/out average",
        "Longest losing run",
    }
)
"""Home's tiles with no entry yet. It only ever shrinks."""

FILTERS = (
    "rupees_on_a_trade",
    "rupees",
    "figure_whole",
    "count",
    "minutes",
    "hold",
    "lots",
    "usual_size",
    "price",
    "signed_percent",
    "out_of_a_hundred_beside",
    "out_of_a_hundred",
)
_OUTPUT = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_FILTER = re.compile(r"\|\s*(" + "|".join(FILTERS) + r")\b")


def printed_places() -> set[str]:
    """Every place a template prints a figure, as ``template: expression``."""
    places = set()
    for path in sorted(TEMPLATES.rglob("*.html")):
        for m in _OUTPUT.finditer(path.read_text()):
            expression = " ".join(m.group(1).split())
            if _FILTER.search(expression):
                places.add(f"{path.relative_to(TEMPLATES)}: {expression}")
    return places


def unwritten() -> list[str]:
    return [line for line in UNWRITTEN.read_text().splitlines() if line.strip()]


def claimed() -> set[str]:
    return {place for e in FR.ENTRIES for place in e.printed_at}


# ---------- Gate 1: every printed figure has an entry ----------


def test_every_place_a_figure_is_printed_has_an_entry_or_is_listed_as_unwritten():
    missing = sorted(printed_places() - claimed() - set(unwritten()))
    assert not missing, "a figure printed with no entry:\n" + "\n".join(missing)


def test_every_place_an_entry_claims_is_printed():
    gone = sorted(claimed() - printed_places())
    assert not gone, "an entry claims a place no template prints:\n" + "\n".join(gone)


def test_the_unwritten_list_names_only_places_still_printed_and_unclaimed():
    listed = unwritten()
    assert len(listed) == len(set(listed)), "a place is listed twice"
    assert not set(listed) & claimed(), "a place with an entry is still listed as unwritten"
    assert not set(listed) - printed_places(), "a listed place is no longer printed: delete it"


def test_the_unwritten_list_only_shrinks():
    assert len(unwritten()) <= UNWRITTEN_AT_MOST


def _home_labels() -> set[str]:
    trips = [
        trip("t1", "2026-03-02", "09:20", "09:30", "120.00"),
        trip("t2", "2026-03-03", "09:20", "09:30", "-80.00"),
    ]
    wf = W.build([], trips)
    nums = home_numbers.numbers(trips, {"t1": Decimal(120), "t2": Decimal(-80)}, wf, True)
    return {tile["label"] for tile in nums["general"] + nums["performance"]}


def test_every_home_tile_has_an_entry_or_is_listed_as_unwritten():
    tiles = {t for e in FR.ENTRIES for t in e.tiles}
    labels = _home_labels()
    assert not labels - tiles - UNWRITTEN_TILES
    assert not tiles & UNWRITTEN_TILES
    assert not (tiles | UNWRITTEN_TILES) - labels


# ---------- Gate 1: what an entry says ----------


def test_each_entry_names_its_figure_formula_rows_unit_and_rounding():
    assert FR.ENTRIES
    keys = [e.key for e in FR.ENTRIES]
    assert len(keys) == len(set(keys))
    for e in FR.ENTRIES:
        assert e.name.strip() and e.plain.strip() and e.formula.strip(), e.key
        assert "\n" not in e.plain, e.key
        assert e.rows in (FR.EVERY_CLOSED_TRADE, FR.SAME_DAY_ONLY), e.key
        assert e.unit in FR.UNITS, e.key
        assert e.rounding in FR.ROUNDINGS.values(), e.key


def test_money_figures_count_every_closed_trade_and_behaviour_figures_same_day_trades_only():
    for e in FR.ENTRIES:
        assert e.rows == (FR.EVERY_CLOSED_TRADE if e.kind == FR.MONEY else FR.SAME_DAY_ONLY), e.key


# ---------- Gate 2: qlib's operators, exactly as qlib names them ----------


def test_the_registry_pins_the_qlib_commit_its_operators_are_copied_from():
    assert re.fullmatch(r"[0-9a-f]{40}", FR.OPERATORS_COMMIT)
    assert FR.OPERATORS_COMMIT.startswith("8a16503")
    assert FR.OPERATORS_COMMIT in (FR.__doc__ or "")
    assert "qlib/data/ops.py" in (FR.__doc__ or "")


def test_the_operators_are_qlibs_own_list():
    # The operators of OpsList in qlib/data/ops.py at the pinned commit, every one but the
    # loaders (Feature, PFeature), the instrument switch (ChangeInstrument) and the resampler
    # (TResample), which read qlib's own store and have no meaning over a trader's rows.
    assert set(FR.OPERATORS) == {
        "Rolling", "Ref", "Max", "Min", "Sum", "Mean", "Std", "Var", "Skew", "Kurt", "Med",
        "Mad", "Slope", "Rsquare", "Resi", "Rank", "Quantile", "Count", "EMA", "WMA", "Corr",
        "Cov", "Delta", "Abs", "Sign", "Log", "Power", "Add", "Sub", "Mul", "Div", "Greater",
        "Less", "And", "Or", "Not", "Gt", "Ge", "Lt", "Le", "Eq", "Ne", "Mask", "IdxMax",
        "IdxMin", "If",
    }  # fmt: skip
    for name, meaning in FR.OPERATORS.items():
        assert meaning.strip(), name


def test_each_addition_is_marked_as_scopes_and_defined_in_one_line():
    assert not set(FR.ADDITIONS) & set(FR.OPERATORS)
    for name, meaning in FR.ADDITIONS.items():
        assert meaning.startswith("Scope's own:"), name
        assert "\n" not in meaning, name


def _calls(formula: str) -> set[str]:
    """The operators and constants a formula names; its fields are written ``$name``."""
    tree = ast.parse(formula.replace("$", "F_"), mode="eval")
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and not n.id.startswith("F_")}


def _fields(formula: str) -> set[str]:
    return set(re.findall(r"\$(\w+)", formula))


def test_every_formula_uses_only_qlibs_operators_and_the_marked_additions():
    known = set(FR.OPERATORS) | set(FR.ADDITIONS)
    for e in FR.ENTRIES:
        assert _calls(e.formula) <= known, (e.key, _calls(e.formula) - known)
        assert _fields(e.formula) <= set(FR.FIELDS), (e.key, _fields(e.formula) - set(FR.FIELDS))


def test_every_rolling_operator_reads_the_whole_rows_with_qlibs_window_of_zero():
    # qlib: "When the window is set to 0, the behaviour of the operator should follow
    # `expanding`". A figure is its formula's value at the last of its rows.
    rolling = {"Sum", "Mean", "Count", "Max", "Min", "Med"}
    for e in FR.ENTRIES:
        tree = ast.parse(e.formula.replace("$", "F_"), mode="eval")
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and n.func.id in rolling:
                assert isinstance(n.args[1], ast.Constant) and n.args[1].value == 0, e.key


def test_nothing_is_imported_from_qlib():
    source = Path(FR.__file__).read_text()
    tree = ast.parse(source)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            assert not any(a.name.split(".")[0] == "qlib" for a in n.names)
        if isinstance(n, ast.ImportFrom):
            assert (n.module or "").split(".")[0] != "qlib"


# ---------- What a trader reads: PlusEV notation, never the source's name ----------


def test_each_entry_shows_its_formula_as_plusev_notation():
    assert FR.NOTATION_LABEL == "PlusEV notation"
    for e in FR.ENTRIES:
        assert e.notation == e.formula, e.key


def _trader_facing_words() -> list[str]:
    words = [FR.NOTATION_LABEL, FR.EVERY_CLOSED_TRADE, FR.SAME_DAY_ONLY, *FR.UNITS]
    words += [*FR.ROUNDINGS.values(), *FR.ADDITIONS.values(), *FR.FIELDS.values()]
    for e in FR.ENTRIES:
        words += [e.name, e.plain, e.notation, e.rows, e.unit, e.rounding]
    return words


def test_no_word_a_trader_reads_names_qlib():
    # The source is named in the registry's header only. Every page is drawn from the templates
    # and the api's own words, and the registry's entries are what a page or an export of a
    # figure shows, so none of them may say it.
    assert not [w for w in _trader_facing_words() if "qlib" in w.lower()]
    for path in TEMPLATES.rglob("*.html"):
        assert "qlib" not in path.read_text().lower(), path
    for path in (ROOT / "services/production").rglob("*.py"):
        if path.name != "figure_registry.py":
            assert "qlib" not in path.read_text().lower(), path
