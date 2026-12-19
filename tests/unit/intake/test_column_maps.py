"""TICKET-1287: a broker's file is read from a declared map, not from a hand-written reader.

Gate 1: the schema, the generic reader and the decoder registry exist, and a map that breaks the
schema fails when it loads, with the field named. Gate 2: Zerodha, Upstox, Angel One and Fyers
are read from their maps, their goldens are the bytes they were before, and their hand-written
readers are gone. Gate 3: column order and extra columns don't change which map is chosen; a
file two maps match is refused, naming both; no map's file matches another map. Gate 4: every
map ships a made-up fixture and a golden. Gate 6: a draft map made from column names alone.

Every header and row here is made up.
"""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.util
import io
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts import make_zerodha_fixture as zfix
from services.production.ctr.adapters import filemap
from services.production.ctr.intake import outcomes as oc
from services.production.ctr.intake import pipeline as pl
from services.production.ctr.reconstruct import reconstruct
from services.production.ctr.snapshot import canonical_json, snapshot
from services.shared.schemas import scope_v1 as s

ADAPTERS = Path("services/production/ctr/adapters")
MAPPED = ("zerodha_tradebook_v1", "upstox_trades_v1", "angelone_trades_v1", "fyers_tradebook_v1")
GONE = ("zerodha_tradebook", "upstox_trades", "angelone_trades", "fyers_tradebook")

# The goldens' sha256 as they stood on main before this ticket (commit 4f401ab0), read with
# shasum from the committed files. The maps must reproduce them byte for byte.
GOLDEN_BEFORE = {
    "data/golden/zerodha_tradebook_sample.ctr.json": (
        "0b83b5db974624c02b7b0afb83def02d10d885a6d4ffb923d037de85c0517190"
    ),
    "data/golden/upstox_trades_sample.ctr.json": (
        "f183693c338a0e41d1a999a4e423a5710d97cb3fe514118f286df401b9c223e3"
    ),
    "data/golden/angelone_trades_sample.ctr.json": (
        "5b8f18790ec46cbf0aaa1ba4a1eae30cf63073488e1e1db11436bb0f175e7934"
    ),
    # Moved by hand for TICKET-1300 (MCX contracts Fyers names by month), from
    # 101ccd7bce3611a1ab04066b9e7fc38e94e8ad8141d25d754fd9f24766a848f3. The fixture gained five
    # Commodity rows, worked by hand before the map was run:
    # * C1, CRUDEOIL26DEC7900CE: MCX's December 2026 crude future is Fri 18 Dec (listed), the
    #   option two business days before it, 17 then 16 Dec, so expiry 16 Dec 2026. Bought 100 at
    #   90.00 (9000.00), sold 100 at 104.50 (10450.00): 10450.00 - 9000.00 = 1450.00.
    # * C2, GOLDM26NOV130000PE: the December 2026 Gold Mini future is the 5th, a Saturday, so Fri
    #   4 Dec; its tender period is its last 3 business days, 2, 3 and 4 Dec; the option is 3
    #   business days before 2 Dec: 1 Dec, 30 Nov, 27 Nov (28 and 29 Nov a weekend), so expiry
    #   27 Nov 2026. Bought 10 at 1520.00 (15200.00), sold 10 at 1388.50 (13885.00):
    #   13885.00 - 15200.00 = -1315.00.
    # * Refused: SILVERM26NOV150000PE (no Silver Mini options rule is held for November 2026).
    # So rows_in 10 -> 15, fills 7 -> 11, and two MCX trips beside the earlier ones, which are
    # unchanged (tests/reproducibility/test_golden_fyers.py holds the same figures).
    "data/golden/fyers_tradebook_sample.ctr.json": (
        "9d4bdad88222abf4fd1828f65bcac0a3c719b6a3c4cbdf8b457b9016186e7105"
    ),
}


def test_the_fyers_golden_holds_the_two_mcx_trips_worked_above():
    golden = Path("data/golden/fyers_tradebook_sample.ctr.json")
    g = yaml.safe_load(golden.read_text(encoding="utf-8"))
    assert (g["parse"]["rows_in"], g["parse"]["fills_parsed"]) == (15, 11)
    mcx = {
        (t["symbol"], t["expiry"], t["gross_pnl"])
        for t in g["reconstruction"]["round_trips"]
        if t["exchange"] == "MCX"
    }
    assert mcx == {("CRUDEOIL", "2026-12-16", "1450.00"), ("GOLDM", "2026-11-27", "-1315.00")}


def module(name: str):
    """A module this ticket adds, or a failed assertion naming it (never an ImportError)."""
    full = f"services.production.ctr.adapters.{name}"
    assert importlib.util.find_spec(full) is not None, f"{full} does not exist"
    return importlib.import_module(full)


def adapter(adapter_id: str) -> oc.Adapter:
    found = oc.adapter_for(adapter_id)
    assert found is not None, adapter_id
    return found


def mapped() -> list[oc.Adapter]:
    return [a for a in oc.ADAPTERS if getattr(a, "read_map", None) is not None]


def read_upload(content: bytes):
    text = pl.text_of(content)
    chosen = oc.select_adapter(text)
    assert chosen is not None, "no map chose the file"
    return chosen, chosen.parse(text.splitlines(), trader_id="FIXTURE", raw_hash="0" * 64)


def zerodha_csv(columns: list[str], rows: list[dict[str, str]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([row.get(c, "") for c in columns])
    return out.getvalue().encode()


def zerodha_rows() -> list[dict[str, str]]:
    return [dict(zip(zfix.HEADER, r, strict=True)) for r in zfix.ROWS]


# ---------- gate 1: the schema, the generic reader, the decoder registry ----------


def test_the_generic_reader_and_the_decoder_registry_exist():
    columns = module("columns")
    symbols = module("symbols")
    assert callable(columns.parse)
    assert {"nse_trading_symbol", "nse_trading_symbol_derivative", "upstox_contract",
            "angelone_contract"} <= set(symbols.DECODERS)  # fmt: skip


def _broken(tmp_path: Path, edit) -> Path:
    raw = yaml.safe_load((ADAPTERS / "zerodha_filemap.yaml").read_text(encoding="utf-8"))
    edit(raw)
    path = tmp_path / "broken_filemap.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("edit", "field"),
    [
        (lambda r: r["read"]["side"].pop("column"), "read.side.column"),
        (lambda r: r["read"]["instrument"].update(decoder="no_such_grammar"),
         "read.instrument.decoder"),
        (lambda r: r["read"]["quantity"].update(column="not a column"), "read.quantity.column"),
        (lambda r: r["read"].update(colour="blue"), "read.colour"),
        (lambda r: r["read"].pop("golden"), "read.golden"),
    ],
)  # fmt: skip
def test_a_map_that_breaks_the_schema_fails_at_load_with_the_field_named(tmp_path, edit, field):
    assert "read" in yaml.safe_load((ADAPTERS / "zerodha_filemap.yaml").read_text()), (
        "the Zerodha map has no read: section"
    )
    with pytest.raises(filemap.InvalidFileMap) as refused:
        filemap.load(_broken(tmp_path, edit))
    assert field in str(refused.value)


# ---------- gate 2: the four readers are maps, their goldens unchanged, the code gone ----------


@pytest.mark.parametrize("name", GONE)
def test_the_hand_written_reader_is_deleted(name):
    assert importlib.util.find_spec(f"services.production.ctr.adapters.{name}") is None
    assert not (ADAPTERS / f"{name}.py").exists()


def test_the_four_brokers_are_read_from_their_maps_and_dhan_and_groww_stay_as_they_are():
    assert sorted(a.adapter_id for a in mapped()) == sorted(MAPPED)
    for kept in ("dhan_tradebook_v1", "groww_orders_v1"):
        assert getattr(adapter(kept), "read_map", None) is None


@pytest.mark.parametrize(("path", "sha"), sorted(GOLDEN_BEFORE.items()))
def test_each_golden_is_the_bytes_it_was_before_and_the_map_reproduces_it(path, sha):
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == sha
    (owner,) = [a for a in mapped() if a.read_map.golden == path]
    content = Path(owner.read_map.fixture).read_bytes()
    parsed = owner.parse(
        pl.text_of(content).splitlines(),
        trader_id="FIXTURE",
        raw_hash=hashlib.sha256(content).hexdigest(),
    )
    built = canonical_json(snapshot(parsed, reconstruct(parsed.fills, fees_available=False)))
    assert hashlib.sha256(built.encode("utf-8")).hexdigest() == sha


# ---------- gate 3: selection ----------


def test_column_order_and_extra_columns_do_not_change_the_map_or_the_fills():
    rows = zerodha_rows()
    _, before = read_upload(zerodha_csv(list(zfix.HEADER), rows))
    shuffled = [*reversed(zfix.HEADER), "Broker remarks"]
    chosen, after = read_upload(zerodha_csv(shuffled, rows))
    assert chosen.adapter_id == "zerodha_tradebook_v1"
    assert [f.fill_id for f in after.fills] == [f.fill_id for f in before.fills]
    assert [r.reason for r in after.rejected] == [r.reason for r in before.rejected]


def test_names_are_matched_after_case_spaces_and_punctuation_are_set_aside():
    spelled = {h: h.upper().replace("_", " ") for h in zfix.HEADER}
    rows = [{spelled[k]: v for k, v in row.items()} for row in zerodha_rows()]
    chosen, got = read_upload(zerodha_csv(list(spelled.values()), rows))
    assert chosen.adapter_id == "zerodha_tradebook_v1" and len(got.fills) == 21


def test_a_file_two_maps_match_is_refused_naming_both():
    fyers = adapter("fyers_tradebook_v1").header
    both = zerodha_csv([*zfix.HEADER, *fyers], zerodha_rows()[:2])
    text = pl.text_of(both)
    assert oc.select_adapter(text) is None
    decision = oc.check_format(text)
    assert decision.outcome is s.ImportOutcome.REJECTED
    said = oc.rejection_for(decision)
    assert "Zerodha" in said and "Fyers" in said


def _shapes(a: oc.Adapter) -> list[tuple[str, ...]]:
    return [a.header, *a.also_headers]


def test_no_maps_required_columns_match_another_brokers_file():
    """The repo test: a file in one broker's own shape is chosen by its own map only."""
    assert hasattr(oc, "matching_adapters"), "selection names no list of matching maps"
    for owner in oc.ADAPTERS:
        for shape in _shapes(owner):
            text = ",".join(shape) + "\n"
            matched = [a.adapter_id for a in oc.matching_adapters(text)]
            assert matched == [owner.adapter_id], (owner.adapter_id, shape, matched)


def test_the_overlap_check_catches_a_map_whose_required_columns_another_file_holds():
    zerodha = getattr(adapter("zerodha_tradebook_v1"), "read_map", None)
    assert zerodha is not None, "Zerodha is not read from a map"
    loose = module("read_map").overlaps
    assert loose([zerodha, zerodha]) != []
    assert loose([a.read_map for a in mapped()]) == []


# ---------- gate 4: every map ships a made-up fixture and a golden ----------


def test_every_map_names_a_fixture_and_a_golden_that_exist_and_are_committed():
    maps = sorted(ADAPTERS.glob("*_filemap.yaml"))
    read = [p for p in maps if "read" in (yaml.safe_load(p.read_text(encoding="utf-8")) or {})]
    assert len(read) == len(MAPPED)
    for path in read:
        fm = filemap.load(path)
        assert fm.read is not None
        for kept in (fm.read.fixture, fm.read.golden):
            assert Path(kept).is_file(), (path.name, kept)
            done = subprocess.run(["git", "check-ignore", "-q", kept], check=False)
            assert done.returncode == 1, f"{kept} is gitignored"


# ---------- gate 6: a draft map from the column names ----------


def test_a_draft_from_a_zerodha_shaped_header_names_the_right_column_for_every_required_field():
    draft = module("draft_map")
    made = draft.draft(tuple(zfix.HEADER))
    assert made["verified"] is False
    picked = {p["field"]: p["column"] for p in made["picks"]}
    assert picked["timestamp"] == "order_execution_time"
    assert picked["side"] == "trade_type"
    assert picked["quantity"] == "quantity"
    assert picked["price"] == "price"
    assert picked["symbol"] == "symbol"
    assert picked["exchange"] == "exchange"
    assert picked["trade_id"] == "trade_id"
    assert all(0 < p["score"] <= 1 for p in made["picks"])
