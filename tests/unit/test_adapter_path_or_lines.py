"""TICKET-1268: a reader given a str or a Path takes it as a path, never as the file's text."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.production.ctr.adapters import dhan_tradebook
from services.production.ctr.intake import outcomes as oc


@pytest.mark.parametrize("as_type", [str, Path])
@pytest.mark.parametrize("adapter", oc.ADAPTERS, ids=lambda a: a.adapter_id)
def test_a_missing_file_is_named(adapter, as_type, tmp_path):
    missing = tmp_path / "not-there.csv"

    with pytest.raises(ValueError, match=re.escape(f"no such file: {missing}")):
        adapter.parse(as_type(missing), trader_id="t", raw_hash="0" * 64)


def test_a_path_given_as_a_str_reads_the_file():
    fixture = Path("data/fixtures/dhan_tradebook_sample.csv")

    as_str = dhan_tradebook.parse(str(fixture), trader_id="t", raw_hash="0" * 64)

    assert as_str == dhan_tradebook.parse(fixture, trader_id="t", raw_hash="0" * 64)
    assert as_str.rows_in > 0
