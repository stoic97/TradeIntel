"""No trader-derived figure in the repository, ever (PRD 10, PRD 14).

> *"The first trader's figures — his budget, his worst hour, his five days, what
> he pays for his charting tool — are his, and if any becomes a constant in the
> code the product has been fitted to one man."*

A figure from a real history reaches code by being typed in while someone is
debugging against it, and it stays because it works. This is the cheap check the
PRD asks for: large numbers in code that is not a fixture, each one either
justified here or not there at all.

It cannot tell a trader's rupees from a byte count, so it does not try. It makes
every large constant deliberate: to add one you add a line here saying what it is.
That is the whole mechanism, and it is worth exactly as much as the care taken
when a new line is added to ALLOWED.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SCANNED = ("services",)
SKIP_PARTS = {"__pycache__", "fixtures", "prereg"}

# Numbers that are allowed to be in the code, and why. A value is allowed
# everywhere it appears; the reason is for whoever reads this next.
ALLOWED: dict[int, str] = {
    1000: "sampler draws and warmup; a dwell cap written as 1000 * 60 * 30; a round line for a big loss",
    1024: "bytes in a kibibyte, in the upload size cap",
    1224: "histories in the synthetic corpus; generated here, from no one",
    3000: "trips per run in a synthetic sweep",
    4000: "sampler draws, and the floats per parameter they come to",
    2000: "bootstrap resamples",
    2007: "a citation year (Papaspiliopoulos, Roberts and Skold)",
    2018: "a citation year",
    2019: "the first year index closes are kept for (from 1 Jan 2019), to settle an option held to expiry",
    2020: "a citation year, and a synthetic series start",
    2026: "the current year, in dates and in examples",
    2027: "the year of the NSE and BSE holiday lists that exchange_closures.yaml holds ahead",
    78111: "NSE circular NSE/CMTR/78111, the 2027 capital market holidays, cited in exchange_closures.yaml",
    78112: "NSE circular NSE/FAOP/78112, the 2027 futures and options holidays, cited in exchange_closures.yaml",
    20261222: "BSE notice 20261222-8, its 2027 trading holidays, cited in exchange_closures.yaml",
    5000: "the strike in the synthetic instrument used in examples and fixtures",
    8000: "the port the local development server listens on",
    2006: "the year in the Office Open XML namespace URLs a workbook is read by",
    2021: "a year in the dates of MCX's circulars (MCX/TRD/931/2020 to 586/2022) that mcx_sessions.yaml cites, and of its 2021-2023 lines",
    2023: "the month BSE's SENSEX monthly expiry moved to Friday (May 2023), in the expiry-weekday table",
    2025: "the months NSE and BSE moved their expiry weekdays (Jan and Sep 2025); and 2025 in symbol examples",
    26000: "a strike in a trading-symbol example (NIFTY25N1826000CE)",
    300_000: "a line longer than the CSV reader's field limit, in a test of a file that has one",
    50000: "the upload row cap",
    20260302: "the B2 shuffle test's fixed seed, an arbitrary number committed before any real file",
    10000: "shuffle draws for the finding bar (spec 5.5a.4), and 10,000 in the text that explains them",
    20261112: "the prior-minute count's shuffle seed, the date it was written; arbitrary, committed before any real file",
    20261113: "blind replay's dealing seed, the date it was written; arbitrary, committed before any real file",
    1_000_000: "a synthetic corpus id base, so two generators cannot collide",
    12345: "the digits 1 to 5, the plain rupee example in formatting.py; a pattern",
    1234567: "the digits 1 to 7, showing Indian grouping (12,34,567) in formatting.py",
    2212: "U+2212, the true minus sign, named by its code point in formatting.py",
    2_000_000: "the same, for the clean-null corpus",
    3_000_000: "the same, for the adversarial corpus",
    3828: (
        "the number of rows in the first real export, cited as the provenance of "
        "the four facts the Dhan adapter establishes rather than assumes. A count "
        "of lines in a file is not a figure from anyone's trading, and dropping it "
        "would leave those four facts looking like assertions. Kept deliberately."
    ),
}

# Comma groups included on purpose: prose writes 3,828 and the first version of
# this check could not see it, which is the one number in the repository that
# most needed a decision recorded against it.
NUMBER = re.compile(r"(?<![\w.])(\d[\d,_]*\d)(?![\w.])")
THRESHOLD = 1000
# The number in a ticket key ("TICKET-1053") is a reference, not a figure. Only that
# token is exempt, and only inside a comment: any other number on the line still counts.
TICKET_KEY = re.compile(r"\bTICKET-\d+\b")


def without_ticket_keys(line: str) -> str:
    """The line with each ticket key inside its comment blanked out."""
    start = line.find("#")
    if start < 0:
        return line
    return line[:start] + TICKET_KEY.sub("TICKET", line[start:])


def files() -> list[Path]:
    out: list[Path] = []
    for root in SCANNED:
        for path in Path(root).rglob("*"):
            if path.suffix not in (".py", ".html"):
                continue
            if SKIP_PARTS & set(path.parts):
                continue
            out.append(path)
    return out


def test_there_are_files_to_scan():
    assert len(files()) > 30, "the glob matched almost nothing"


def test_no_unexplained_large_number_is_in_the_code():
    found: dict[int, list[str]] = {}
    for path in files():
        for line_no, line in enumerate(path.read_text().splitlines(), start=1):
            if "noqa: figure" in line:
                continue
            for raw in NUMBER.findall(without_ticket_keys(line)):
                value = int(raw.replace("_", "").replace(",", ""))
                if value < THRESHOLD or value in ALLOWED:
                    continue
                found.setdefault(value, []).append(f"{path}:{line_no}")

    assert not found, (
        "large numbers in non-fixture code. Each is either a trader's figure, "
        "which must go, or a constant, which needs a line in ALLOWED saying what "
        "it is:\n"
        + "\n".join(f"  {value}: {', '.join(where)}" for value, where in sorted(found.items()))
    )


def _scan_a_tree(tmp_path, monkeypatch, source: str) -> None:
    """Run the guard on a one-file tree of its own, so no real file is touched."""
    target = tmp_path / "services" / "sample.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    try:
        test_no_unexplained_large_number_is_in_the_code()
    finally:
        target.unlink()


def test_a_ticket_number_in_a_comment_is_not_a_figure(tmp_path, monkeypatch):
    """TICKET-1094: a comment that names a ticket is not a trader's rupees."""
    _scan_a_tree(tmp_path, monkeypatch, "x = 1  # see TICKET-1053\n# TICKET-1054 explains it\n")


@pytest.mark.parametrize(
    "source",
    [
        "loss = 48213\n",
        "loss = 48213  # see TICKET-1053\n",
        "# TICKET-1053: the loss was 48,213 rupees\n",
        "price = 1053  # not a ticket\n",
    ],
)
def test_a_trader_figure_still_fails_beside_a_ticket_number(tmp_path, monkeypatch, source):
    """TICKET-1094: the exemption is the ticket number only, never a figure near it."""
    with pytest.raises(AssertionError):
        _scan_a_tree(tmp_path, monkeypatch, source)
