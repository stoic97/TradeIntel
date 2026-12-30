"""The corpus of hand-worked tradebooks covers each broker reader and each hard case.

``tests/fixtures/oracle/corpus_index.json`` says where each one is held. Held here: every
reference points at a file that exists, and at a case that exists in it; every broker reader the
product registers has a golden; every hard case is covered or listed as missing, with a reason.
Missing ones are reported and do not fail until the corpus slice closes (TICKET-1371).
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

from services.production.ctr.intake import outcomes

INDEX = json.loads(Path("tests/fixtures/oracle/corpus_index.json").read_text(encoding="utf-8"))
HARD_CASES = [
    "held overnight",
    "held across a month end",
    "partial exits",
    "one position split across several fills",
    "options and futures",
    "lots vs quantity",
    "a day with only losses",
    "a record of one trade",
    "two brokers on the same day",
    "expiry day",
    "paise that round differently",
    "Global Transactions vs Trade History",
]


def _references():
    for name, refs in INDEX["hard_cases"].items():
        for ref in refs:
            yield name, ref


@pytest.mark.parametrize(("name", "ref"), list(_references()), ids=lambda v: str(v)[:60])
def test_every_reference_points_at_something_that_exists(name, ref):
    path = Path(ref["file"])
    assert path.exists(), f"{name}: {path} is not there"
    case = ref.get("case")
    if case and path.suffix == ".json":
        body = json.loads(path.read_text(encoding="utf-8"))
        known = (
            set(body.get("cases", {}))
            | set(body.get("expected", {}))
            | set(body.get("scalars", {}))
        )
        known |= {t["id"] for t in body.get("trades", [])}
        assert case in known, f"{name}: {path} has no {case}"


def test_every_hard_case_is_covered_or_listed_as_missing():
    named = set(INDEX["hard_cases"]) | set(INDEX["missing"])
    assert named == set(HARD_CASES), sorted(named ^ set(HARD_CASES))
    assert not set(INDEX["hard_cases"]) & set(INDEX["missing"])


def test_every_broker_reader_has_a_golden_worked_by_hand():
    for reader, held in INDEX["readers"].items():
        assert Path(held["golden"]).exists(), reader
        if held["hand_worked"]:
            text = Path(held["worked_in"]).read_text(encoding="utf-8").lower()
            assert "by hand" in text or "hand-" in text, reader
        else:
            assert held["gap"], f"{reader}: say what is not worked by hand"


def test_every_registered_reader_is_in_the_corpus():
    registered = {a.adapter_id for a in outcomes.ADAPTERS}
    known = {"dhan_tradebook_v1", "dhan_global_v1", "dhan_joined_v1", "groww_orders_v1"}
    configured = registered - known  # readers built from a file map: one per broker
    held = {r.replace("_", "") for r in INDEX["readers"]}
    uncovered = sorted(a for a in configured if not any(h in a.replace("_", "") for h in held))
    assert not uncovered, f"readers with no hand-worked golden: {uncovered}"


def test_report_what_the_corpus_still_lacks():
    gaps = [f"hard case {k}" for k in INDEX["missing"]] + [
        f"reader {k} not fully worked by hand"
        for k, v in INDEX["readers"].items()
        if not v["hand_worked"]
    ]
    if gaps:
        warnings.warn("corpus gaps: " + "; ".join(sorted(gaps)), stacklevel=1)
