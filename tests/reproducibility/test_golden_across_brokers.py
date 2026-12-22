"""The golden of one review across two brokers (TICKET-1289, gates 4 and 5).

A known input, a committed expected output, as the broker goldens beside this file. The input is
two made-up brokers' own records (data/fixtures/across_brokers_sample.json); the golden
(data/golden/across_brokers_sample.json) is each broker's figures read alone, and the record
across both. Every figure below was worked by hand from the fixture before the golden was
written, so the golden is checked against arithmetic, not against itself:

  Zerodha  T1  2 Nov  09:20  NIFTY      gross 1000.00  charges 40.00  net  960.00
  Zerodha  T2  2 Nov  14:05  BANKNIFTY  gross -300.00  charges 18.50  net -318.50
  Zerodha  T3  3 Nov  10:10  NIFTY      gross -200.00  charges 20.00  net -220.00
  Zerodha  T4  3 Nov  15:00  BANKNIFTY  gross  400.00  charges 27.60  net  372.40  held to 4 Nov
  Zerodha  T5  4 Nov  10:30  NIFTY      gross   40.00  charges 19.20  net   20.80
  Dhan     T1  2 Nov  11:15  NIFTY      gross -500.00  charges 25.00  net -525.00
  Dhan     T2  2 Nov  13:30  CRUDEOIL   gross  300.00  charges 12.00  net  288.00
  Dhan     T3  4 Nov  09:45  NIFTY      gross  150.00  charges 16.75  net  133.25

  Each broker alone (gate 5: what its own review shows, with or without a combined review). Its
  days, whole and books read its same-day trades; a position held past the day is on its own line
  and in none of them. Its charges are every trip's, the held one's too, as its own review's are:
    Zerodha  T4 is held past the day: 1 held, not counted (its 372.40 is in no figure below)
             2 Nov: 960.00 - 318.50 = 641.50 over 2;  3 Nov: -220.00 over 1 (T3 only, not T4)
             4 Nov: 20.80 over 1 (T5)
             whole 641.50 - 220.00 + 20.80 = 442.30
             charges 40.00 + 18.50 + 20.00 + 27.60 + 19.20 = 125.30
             NIFTY options 960.00 - 220.00 + 20.80 = 760.80;  BANKNIFTY options -318.50 (T2 only)
    Dhan     nothing held: 0 held
             2 Nov: -525.00 + 288.00 = -237.00 over 2;  4 Nov: 133.25 over 1
             whole -237.00 + 133.25 = -103.75;  charges 25.00 + 12.00 + 16.75 = 53.75
             NIFTY options -525.00 + 133.25 = -391.75;  Crude options 288.00

  Across both (gate 4: same day, different charges):
    2 Nov: 960.00 - 318.50 - 525.00 + 288.00 = 404.50 over 4 (= 641.50 - 237.00)
    3 Nov: -220.00 over 1 (= Zerodha's own 3 Nov; summing every trip would give
           -220.00 + 372.40 = 152.40 over 2, a day neither broker's own review prints)
    4 Nov: 133.25 + 20.80 = 154.05 over 2 (T4 closed this day and is counted on no day)
    whole 404.50 - 220.00 + 154.05 = 338.55 (= 442.30 - 103.75)
    held: 1 (Zerodha's T4) + 0 = 1, on its own line
    charges: Zerodha 125.30, Dhan 53.75, each its own, never mixed
    books: "Zerodha · NIFTY options" 760.80, "Zerodha · BANKNIFTY options" -318.50,
           "Dhan · NIFTY options" -391.75, "Dhan · Crude options" 288.00
    eight trips: both brokers' T1, T2 and T3 stay two trips each, each with its own gross and net;
    Zerodha's T4 is kept, marked held

  As printed, in whole rupees (what the pages show; every rupee figure is cut toward zero). Each
  broker's own review prints a trade as the step between its day's running result before and
  after it, both cut (``trade_nets``, the trades in the order they closed), and a day or a book
  as those trades' figures added (``printed_sum``); its same-day whole is the exact sum cut once.
  The combined page adds each broker's own printed figure; it never cuts a sum of two brokers':
    Zerodha  2 Nov: T1 runs 0 -> 960.00, printed 960; T2 runs 960.00 -> 641.50, printed
                    641 - 960 = -319; the day 960 - 319 = 641
             3 Nov: T3 -220 (T4, held, runs -220.00 -> 152.40 and is printed 372, in no figure)
             4 Nov: T5 20.80, printed 20
             whole 442.30 cut: 442
             NIFTY options 960 - 220 + 20 = 760;  BANKNIFTY options -319
    Dhan     2 Nov: T1 -525; T2 runs -525.00 -> -237.00, printed 288; the day -237
             4 Nov: T3 133.25, printed 133
             whole -103.75 cut: -103
             NIFTY options -525 + 133 = -392;  Crude options 288
    Combined 2 Nov 641 - 237 = 404;  3 Nov -220;  4 Nov 20 + 133 = 153 (cutting 154.05 once
             gives 154, a rupee more than the two brokers' own 4 Nov added)
             whole 442 - 103 = 339 (cutting 338.55 once gives 338)
             books 760, -319, -392, 288 (cutting -318.50 and -391.75 gives -318 and -391)

If the rebuild differs from the committed golden, a number changed: read the diff with
``uv run python scripts/regenerate_golden.py --across-brokers`` before regenerating.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts.regenerate_golden import ACROSS_FIXTURE, ACROSS_GOLDEN, build_across_brokers

HAND_ALONE = {
    "zerodha": {
        "days": [
            {"day": "2026-11-02", "net": "641.50", "trades": 2},
            {"day": "2026-11-03", "net": "-220.00", "trades": 1},
            {"day": "2026-11-04", "net": "20.80", "trades": 1},
        ],
        "whole": "442.30",
        "charges": "125.30",
        "books": {"NIFTY options": "760.80", "BANKNIFTY options": "-318.50"},
        "held": 1,
    },
    "dhan": {
        "days": [
            {"day": "2026-11-02", "net": "-237.00", "trades": 2},
            {"day": "2026-11-04", "net": "133.25", "trades": 1},
        ],
        "whole": "-103.75",
        "charges": "53.75",
        "books": {"NIFTY options": "-391.75", "Crude options": "288.00"},
        "held": 0,
    },
}

HAND_COMBINED_DAYS = [
    {"day": "2026-11-02", "net": "404.50", "trades": 4},
    {"day": "2026-11-03", "net": "-220.00", "trades": 1},
    {"day": "2026-11-04", "net": "154.05", "trades": 2},
]
HAND_WHOLE = "338.55"
HAND_HELD = 1
HAND_CHARGES = {"Zerodha": "125.30", "Dhan": "53.75"}
HAND_BOOKS = {
    "Zerodha · NIFTY options": "760.80",
    "Zerodha · BANKNIFTY options": "-318.50",
    "Dhan · NIFTY options": "-391.75",
    "Dhan · Crude options": "288.00",
}
# (combined id, broker, its own id, day, book, gross, net, held), each from the fixture table above
ZB = "Zerodha · BANKNIFTY options"
HAND_TRIPS = {
    (
        "zerodha:T1",
        "Zerodha",
        "T1",
        "2026-11-02",
        "Zerodha · NIFTY options",
        "1000.00",
        "960.00",
        False,
    ),
    ("zerodha:T2", "Zerodha", "T2", "2026-11-02", ZB, "-300.00", "-318.50", False),
    (
        "zerodha:T3",
        "Zerodha",
        "T3",
        "2026-11-03",
        "Zerodha · NIFTY options",
        "-200.00",
        "-220.00",
        False,
    ),
    ("zerodha:T4", "Zerodha", "T4", "2026-11-03", ZB, "400.00", "372.40", True),
    (
        "zerodha:T5",
        "Zerodha",
        "T5",
        "2026-11-04",
        "Zerodha · NIFTY options",
        "40.00",
        "20.80",
        False,
    ),
    ("dhan:T1", "Dhan", "T1", "2026-11-02", "Dhan · NIFTY options", "-500.00", "-525.00", False),
    ("dhan:T2", "Dhan", "T2", "2026-11-02", "Dhan · Crude options", "300.00", "288.00", False),
    ("dhan:T3", "Dhan", "T3", "2026-11-04", "Dhan · NIFTY options", "150.00", "133.25", False),
}

# As printed, in whole rupees, each from the "As printed" arithmetic above.
HAND_PRINTED_ALONE = {
    "zerodha": {
        "days": {"2026-11-02": "641", "2026-11-03": "-220", "2026-11-04": "20"},
        "books": {"NIFTY options": "760", "BANKNIFTY options": "-319"},
        "whole": "442",
    },
    "dhan": {
        "days": {"2026-11-02": "-237", "2026-11-04": "133"},
        "books": {"NIFTY options": "-392", "Crude options": "288"},
        "whole": "-103",
    },
}
HAND_PRINTED_COMBINED = {
    "days": {"2026-11-02": "404", "2026-11-03": "-220", "2026-11-04": "153"},
    "books": {
        "Zerodha · NIFTY options": "760",
        "Zerodha · BANKNIFTY options": "-319",
        "Dhan · NIFTY options": "-392",
        "Dhan · Crude options": "288",
    },
    "whole": "339",
}


def _golden() -> dict:
    return json.loads(ACROSS_GOLDEN.read_text(encoding="utf-8"))


def test_the_fixture_and_golden_are_committed():
    assert ACROSS_FIXTURE.exists(), "the fixture must be in the repo, not generated"
    assert ACROSS_GOLDEN.exists(), (
        "run: uv run python scripts/regenerate_golden.py --across-brokers --yes"
    )
    for path in (ACROSS_FIXTURE, ACROSS_GOLDEN):
        done = subprocess.run(["git", "check-ignore", "-q", str(path)], check=False)
        assert done.returncode != 0, f"{path} is gitignored"


def test_building_twice_gives_identical_bytes():
    assert build_across_brokers() == build_across_brokers()


def test_the_rebuild_matches_the_committed_golden():
    """If this fails, a number changed. Read the diff before regenerating."""
    assert build_across_brokers() == ACROSS_GOLDEN.read_text(encoding="utf-8"), (
        "output differs from the committed golden.\n"
        "Run `uv run python scripts/regenerate_golden.py --across-brokers` to see the diff.\n"
        "Every changed number must be one you meant to change."
    )


# ---------- the committed golden against the figures worked by hand ----------


def test_each_brokers_own_figures_are_the_hand_worked_ones():
    """Gate 5: what each broker's own review is built from, read alone, as worked by hand."""
    assert _golden()["alone"] == HAND_ALONE


def test_the_combined_days_are_the_hand_worked_sums():
    assert _golden()["combined"]["days"] == HAND_COMBINED_DAYS


def test_the_combined_whole_and_charges_are_the_hand_worked_ones():
    combined = _golden()["combined"]
    assert combined["whole"] == HAND_WHOLE
    assert combined["charges"] == HAND_CHARGES
    assert combined["held"] == HAND_HELD


def test_every_book_is_named_by_its_broker_with_the_hand_worked_result():
    assert _golden()["combined"]["books"] == HAND_BOOKS


def test_every_trip_is_its_own_brokers_unchanged():
    trips = {
        (t["id"], t["broker"], t["own_id"], t["day"], t["book"], t["gross"], t["net"], t["held"])
        for t in _golden()["combined"]["trips"]
    }
    assert trips == HAND_TRIPS


def test_the_combined_figures_are_the_sum_of_each_brokers_own():
    """The two halves of the golden agree: across both is each broker's own, added."""
    from decimal import Decimal

    g = _golden()
    alone = g["alone"]
    assert Decimal(g["combined"]["whole"]) == sum(
        (Decimal(a["whole"]) for a in alone.values()), Decimal(0)
    )
    per_day: dict[str, Decimal] = {}
    for a in alone.values():
        for d in a["days"]:
            per_day[d["day"]] = per_day.get(d["day"], Decimal(0)) + Decimal(d["net"])
    assert {d["day"]: Decimal(d["net"]) for d in g["combined"]["days"]} == per_day
    assert g["combined"]["held"] == sum(a["held"] for a in alone.values())
    combined_charges = {k: Decimal(v) for k, v in g["combined"]["charges"].items()}
    assert sum(combined_charges.values(), Decimal(0)) == sum(
        (Decimal(a["charges"]) for a in alone.values()), Decimal(0)
    )


def test_the_fixture_is_made_up():
    assert "Made up" in json.loads(Path(ACROSS_FIXTURE).read_text(encoding="utf-8"))["about"]


# ---------- as printed: each combined figure is each broker's own printed figure, added ----------


def test_each_brokers_own_printed_figures_are_the_hand_worked_ones():
    assert _golden()["printed"]["alone"] == HAND_PRINTED_ALONE


def test_the_combined_printed_figures_are_the_hand_worked_ones():
    assert _golden()["printed"]["combined"] == HAND_PRINTED_COMBINED


def test_the_page_adds_each_brokers_own_printed_day_never_a_cut_of_their_sum():
    """4 Nov: Zerodha's own day prints 20 (20.80) and Dhan's 133 (133.25), so the page prints
    153. Cutting the exact 154.05 once would print 154, a day no broker's own review adds to.
    The whole and the books are held to the same rule."""
    from decimal import Decimal

    from scripts.regenerate_golden import across_records
    from services.production.api import all_brokers

    review = all_brokers.build(across_records())
    days = {d.trading_day: d.net for d in review.days}
    assert days["2026-11-04"] == Decimal("153")
    own: dict[str, Decimal] = {}
    for a in HAND_PRINTED_ALONE.values():
        for day, net in a["days"].items():
            own[day] = own.get(day, Decimal(0)) + Decimal(net)
    assert days == own
    assert review.whole == sum(
        (Decimal(a["whole"]) for a in HAND_PRINTED_ALONE.values()), Decimal(0)
    )
    assert {b.name: b.net for b in review.books} == {
        k: Decimal(v) for k, v in HAND_PRINTED_COMBINED["books"].items()
    }
