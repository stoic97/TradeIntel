"""The figure register: every figure a trader can see is listed once, with its definition, the
function that produces it and the pages that print it. A figure printed that is not in the
register fails here, so a new figure cannot skip the proof that follows it.

Report-only for the figures already printed: ``unregistered_baseline.txt`` is the inventory
still to classify, and only shrinks. A figure not in the register and not in that baseline is
new, and fails.
"""

from __future__ import annotations

import importlib
import re
import warnings
from pathlib import Path

from services.production.api import figure_register as register
from tests.helpers import figure_sites

BASELINE = Path("tests/fixtures/figure_register/unregistered_baseline.txt")
DEFINITIONS = Path("docs/product/definitions_v1.md")
KEY = re.compile(r"^[a-z][a-z0-9_]*$")


def _baseline() -> set[str]:
    return {line for line in BASELINE.read_text(encoding="utf-8").splitlines() if line}


def _headings() -> set[str]:
    return {
        m.group(1)
        for m in re.finditer(r"^## (\d+)\.", DEFINITIONS.read_text(encoding="utf-8"), re.M)
    }


def test_keys_are_stable_and_unique():
    keys = [f.key for f in register.REGISTER]
    assert len(keys) == len(set(keys))
    assert all(KEY.match(k) for k in keys), keys


def test_every_figure_names_a_real_definition_section():
    sections = _headings()
    for f in register.REGISTER:
        assert f.definition in sections, f"{f.key}: definitions_v1.md has no section {f.definition}"


def test_every_figure_names_the_function_that_produces_it():
    for f in register.REGISTER:
        module, _, name = f.producer.rpartition(".")
        assert hasattr(importlib.import_module(module), name), f"{f.key}: {f.producer} not found"


def test_every_registered_site_is_printed_somewhere():
    found = figure_sites.sites()
    for f in register.REGISTER:
        assert f.sites, f"{f.key} is printed nowhere"
        for pattern in f.sites:
            assert register.matching(pattern, found), f"{f.key}: nothing prints {pattern}"


def test_a_site_belongs_to_at_most_one_figure():
    owners: dict[str, str] = {}
    for site in figure_sites.sites():
        keys = register.keys_for(site)
        assert len(keys) <= 1, f"{site} is claimed by {keys}"
        if keys:
            owners[site] = keys[0]


def test_a_figure_printed_but_not_in_the_register_is_new_and_fails():
    unknown = sorted(
        s for s in figure_sites.sites() if not register.keys_for(s) and s not in _baseline()
    )
    assert not unknown, (
        "These figures are printed and are not in the figure register "
        "(services/production/api/figure_register.py). Register each with a definition "
        "section and a producing function:\n" + "\n".join(unknown)
    )


def test_the_baseline_only_shrinks():
    found = figure_sites.sites()
    stale = sorted(s for s in _baseline() if s not in found or register.keys_for(s))
    assert not stale, "Remove from unregistered_baseline.txt (registered or gone):\n" + "\n".join(
        stale
    )


def test_report_what_is_still_unregistered():
    left, total = len(_baseline()), len(figure_sites.sites())
    warnings.warn(
        f"figure register: {total - left} of {total} printed figures registered, {left} to go",
        stacklevel=1,
    )
