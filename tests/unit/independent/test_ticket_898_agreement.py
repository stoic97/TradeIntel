"""The independent count and 891's agree on the demo history [TICKET-898, gate item 4].

Runs scripts/compare_898_with_891.py on the repo's demo tradebook and seeded synthetic bars
and requires its verdict: same figures, same denominators, same trips left out for the same
reasons, at the prior minute and at +5/+15/+30/+60. If either script changes without the
other, this fails and names the count that diverged. No figure is pinned here, so a change
to the demo fixture does not break it; only a disagreement does.

Each side takes a position's direction from its own rule: the independent script from its own
s4.7.7 table and s4.7.8 reading, 891 from services/shared/option_direction (the 902 rule), as
production hands it. So a wrong rule on either side shows as a disagreement, never as an
agreement by construction (Rikk's review of 4 Dec, item 1).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from services.shared import option_direction as od

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "compare_898_with_891.py"
_NAME = "compare_898_with_891_for_test"


@pytest.fixture
def harness():
    spec = importlib.util.spec_from_file_location(_NAME, _PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_NAME] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(_NAME, None)


def test_the_two_counts_agree_on_the_demo_history(harness, capsys):
    code = harness.main([])
    out = capsys.readouterr().out
    assert code == 0, out
    assert out.strip().endswith("AGREE"), out


def test_a_wrong_direction_rule_in_my_script_is_caught_not_handed_to_891(
    harness, capsys, monkeypatch
):
    real = harness.mine.direction
    monkeypatch.setattr(harness.mine, "direction", lambda kind, side: -real(kind, side))
    code = harness.main([])
    out = capsys.readouterr().out
    assert code == 1, out
    assert out.strip().endswith("DIVERGE"), out


def test_a_wrong_direction_rule_on_891s_side_is_caught(harness, capsys, monkeypatch):
    real = od.underlying_direction
    flip = {od.Underlying.LONG: od.Underlying.SHORT, od.Underlying.SHORT: od.Underlying.LONG}
    monkeypatch.setattr(od, "underlying_direction", lambda p: flip.get(real(p), od.Underlying.NONE))
    code = harness.main([])
    out = capsys.readouterr().out
    assert code == 1, out
    assert out.strip().endswith("DIVERGE"), out
