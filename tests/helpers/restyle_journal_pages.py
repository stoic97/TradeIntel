"""Moved out of tests/unit/api/test_restyle_journal_pages.py by TICKET-945, so that no test file imports another."""

from __future__ import annotations

import types
from decimal import Decimal

from services.production.journal import month_view, tracker
from services.shared.schemas import scope_v1 as s

NS = types.SimpleNamespace


def an_import(outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS, fees=False):
    return NS(
        id=7,
        outcome=outcome,
        rejection_text="This looks like a profit-and-loss statement.",
        rows_in=1240,
        rows_parsed=1236,
        rows_excluded=4,
        trips_reconstructed=410,
        fees_available=fees,
        density_default_unit="day",
        code_version="abc123",
        adapter_id="dhan_tradebook_v1",
    )


def row(n, why=""):
    return NS(row_no=n, reason=why, raw_text="2026-09-07,NIFTY,BUY,50,101.5")


def day(d, before, after, shrank=False, diff="new"):
    return NS(
        trading_day=d, rows_before=before, rows_after=after, day_shrank=shrank, diff=NS(value=diff)
    )


def journal(id_, start, end, version=1, opened=True):
    return NS(id=id_, period_start=start, period_end=end, version_no=version, opened_at=opened)


# TICKET-1151: a trade card asks by taps only; what was typed before shows read-only.
PROMPTS = (("reason", "What was the trade?"),)
CHOICE_PROMPTS = {
    "reason": ("What was the trade?", (("setup", "My setup"), ("be_in", "Just wanted to be in")))
}


CONTEXT = {
    "import_review.html#first": {
        "imp": an_import(),
        "rejected": [row(12, "no price")],
        "groups": {"g1": [row(30), row(31)]},
        "excluded": [],
        # 1,240 rows in, 1,236 read: 4 set aside, 1 not read and 3 the broker's own lines.
        "set_aside": NS(total=4, unread=1, own_lines=3, repeats=0),
        "first_upload": True,
        "changed_days": [],
        "shrunk_days": [],
        "days": [day("2026-09-07", 0, 120), day("2026-09-08", 0, 90)],
    },
    "import_review.html#later": {
        "imp": an_import(fees=True),
        "rejected": [],
        "groups": {},
        "excluded": [],
        # 1,240 rows in, 1,236 read: 4 set aside, all of them the broker's own lines.
        "set_aside": NS(total=4, unread=0, own_lines=4, repeats=0),
        "first_upload": False,
        "changed_days": ["2026-09-08"],
        "shrunk_days": ["2026-09-08"],
        "days": [
            day("2026-09-07", 120, 120, diff="unchanged"),
            day("2026-09-08", 90, 80, shrank=True),
        ],
    },
    "import_review.html#refused": {
        "imp": an_import(outcome=s.ImportOutcome.REJECTED),
        "rejected": [],
        "groups": {},
        "excluded": [],
        "set_aside": NS(total=0, unread=0, own_lines=0, repeats=0),
        "days": [],
        "first_upload": True,
    },
    # TICKET-1387: the Journal tab. No answers yet, every day looked back at, one day of his.
    "journals.html": {
        "T": tracker.count([], {}),
        "TW": tracker,
        "unlock": {"answered": 0, "of": 10, "width": 0},
        "tonight": None,
        "week": [
            {
                "j": journal(3, "2026-09-08", "2026-09-08"),
                "wd": "Tue",
                "date": 8,
                "net": Decimal(-1200),
                "looked": True,
                "due": False,
            }
        ],
        "worth_rows": [],
        "looked_worth": 0,
        "has_journals": True,
    },
    "journals.html#none": {"T": tracker.count([], {}), "TW": tracker, "has_journals": False},
    # TICKET-906: the catch-up list is a month calendar. One day worth a look and answered,
    # and a two-day Journal in the strip under the grid.
    "journals_catch_up.html": {
        "shown": month_view.month(["2026-09-08"], None),
        "days": {"2026-09-08": journal(3, "2026-09-08", "2026-09-08")},
        "offered": {3: "worth"},
        "answered": {"2026-09-08"},
        "strip": [journal(1, "2026-09-01", "2026-09-02")],
        "prev_title": None,
        "next_title": None,
    },
    "journal.html": {
        "journal": journal(3, "2026-09-08", "2026-09-08", version=2),
        "paragraphs": ["You took 8 trades.", "Your worst came at 10:00."],
        "rows": [
            {
                "trip_id": "t1",
                "net": Decimal(-1200),
                "trade": {
                    "time_in": "10:00",
                    "instrument": "WIDGETOIL 5000 CE",
                    "side": "Buy",
                    "lots": 1,
                    "qty": 100,
                    "held_seconds": 600,
                },
            }
        ],
        "answers": {"t1": {"reason": None}},
        "cards": {
            "t1": {"asks": ["reason"], "said": [], "before": [("Where was your stop?", "100")]}
        },
        "choice_prompts": CHOICE_PROMPTS,
        "all_net": False,
        "note": NS(value="tired"),
        "ask_wtp": True,
        "wtp_question": "Would you pay for this?",
    },
}
