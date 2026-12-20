"""TICKET-1301: Dhan's words point to Global Transactions, and a Dhan P&L report is refused as one.

Two things a Dhan trader could read were wrong. The rejection built from Dhan's file map
still named "All Exchange Transactions" under Profile, a page Dhan no longer shows. And a
Dhan profit-and-loss report, uploaded by mistake, was refused as "a file we do not
recognise": its header sits under a preamble of the account holder's details, so the
format check read the preamble's first line and found nothing it knew.

The fixture (data/fixtures/dhan_pnl_sample.csv) has the shape of Dhan's P&L download, its
preamble labels and its column header, and every value in it is made up.

The words below are typed from the D9 request on the ticket (comment 18678), signed by rikk
on 19 Dec 2026 in the build session (comment 18679).
"""

from __future__ import annotations

from pathlib import Path

from services.production.ctr.adapters import filemap as fm
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.shared.schemas import scope_v1 as s

REPO = Path(__file__).resolve().parents[3]
FIXTURE = REPO / "data" / "fixtures" / "dhan_pnl_sample.csv"
MAP_DIR = REPO / "services" / "production" / "ctr" / "adapters"
TRADER_FACING = REPO / "services" / "production"

# --- the words, typed from comment 18678 ---------------------------------------------------
FILE_NAME = "TRADE_HISTORY_CSV_<client>_<from>_<to>"
MAP_REJECTION_TAIL = (
    "We need the trade-level export: on Dhan it is called 'Global Transactions' and is "
    "under Statements & Reports, then Equity & F&O. A file named "
    f"{FILE_NAME} also works."
)
PNL_REFUSAL = (
    "This is Dhan's profit-and-loss report: one row for each instrument, not a list of your "
    "trades. Download Global Transactions instead, from Statements & Reports, then Equity & "
    "F&O, and upload that."
)
UNKNOWN = "a file we do not recognise"
STALE = ("All Exchange Transactions", "All Statements")


def plan(body: str) -> pl.ImportPlan:
    return pl.plan_import(
        body,
        production=True,
        context=pl.ImportContext(trader_id="t", source_account="A", code_version="test"),
    )


def pnl_text() -> str:
    return pl.text_of(FIXTURE.read_bytes())


# ---------- gate 1: no sentence names a page Dhan no longer shows ----------


def test_no_trader_facing_file_names_a_dhan_page_that_is_gone():
    hits = []
    for path in TRADER_FACING.rglob("*"):
        if path.suffix not in {".py", ".html", ".yaml", ".yml", ".md", ".js"}:
            continue
        body = path.read_text(encoding="utf-8", errors="replace")
        hits += [f"{path.relative_to(REPO)}: {word}" for word in STALE if word in body]
    assert hits == []


def test_the_rejection_from_dhans_map_names_global_transactions_and_the_file_name():
    text = fm.rejection_text(
        fm.load(MAP_DIR / "dhan_filemap.yaml"), looks_like="a tax report", missing="prices"
    )
    assert text == f"This looks like a tax report, and it has no prices. {MAP_REJECTION_TAIL}"


def test_a_map_with_nothing_else_accepted_gives_the_sentence_it_always_did():
    text = fm.rejection_text(
        fm.load(MAP_DIR / "dhan_global_filemap.yaml"), looks_like="a tax report", missing="prices"
    )
    assert text.endswith("is under Statements & Reports, Equity & F&O.")


# ---------- gate 2: a Dhan P&L is refused as a P&L ----------


def test_the_fixture_is_made_up_and_shaped_like_dhans_pnl():
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    assert [line.split(",")[0] for line in lines[:5]] == [
        "PnL report",
        "Name",
        "UCC",
        "Mobile",
        "Email ID",
    ]
    assert lines[6].startswith("Scrip Name,Buy Qty.,Avg. Buy Price,")
    assert "Made Up Trader" in lines[1]
    assert "made.up@example.com" in lines[4]


def test_a_dhan_pnl_is_refused_with_the_pnl_line():
    result = plan(pnl_text())
    assert result.outcome is s.ImportOutcome.REJECTED
    assert result.rejection_text == PNL_REFUSAL


def test_a_dhan_pnl_is_never_a_file_we_do_not_recognise():
    decision = oc.check_format(pnl_text())
    assert decision.looks_like != UNKNOWN
    assert UNKNOWN not in (plan(pnl_text()).rejection_text or "")


def test_the_pnl_is_known_by_its_header_not_by_its_title_line():
    """Without the preamble, the header alone is enough."""
    body = pnl_text()
    header_down = "\n".join(body.splitlines()[6:])
    assert plan(header_down).rejection_text == PNL_REFUSAL


def test_the_pnl_line_carries_nothing_from_the_file():
    refusal = plan(pnl_text()).rejection_text or ""
    for personal in ("Made Up Trader", "ZZZZ00000Z", "0000000000", "made.up@example.com"):
        assert personal not in refusal
