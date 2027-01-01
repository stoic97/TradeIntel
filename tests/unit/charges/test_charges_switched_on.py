"""TICKET-1111: a fresh upload and a re-read work out each trade's charges (gates 2-3).

Synthetic Dhan rows only, sent through the real upload and read-again routes. Three round
trips of made-up WIDGETOIL options: one on 30 Sep 2024 (before the rate table starts, so
"not_priced" and left gross) and two on or after 1 Oct 2024 (calculated).
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from sqlalchemy import select

from services.production.api import charges_words
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.read_again import read_again, upload_older, words
from tests.helpers.upload import upload, upload_client, upload_engine

HEADER = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status"
)
GROSS_LINE = "every rupee figure below is gross"
BEFORE = "2024-09-30"
TABLE_STARTS = "2024-10-01"
NAME = "tradebook_charges.csv"


def _round_trip(day: str, hour: int) -> list[str]:
    """100 options bought at 52.00 and sold at 57.00: gross 500."""
    contract = "WIDGETOIL 17 OCT 6950 CALL"
    return [
        f"{day},{hour:02d}:00:00,{contract},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
        f"{day},{hour:02d}:30:00,{contract},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
    ]


FILE = (
    "\n".join(
        [
            HEADER,
            *_round_trip(BEFORE, 10),
            *_round_trip("2024-10-01", 10),
            *_round_trip("2024-10-02", 10),
        ]
    )
    + "\n"
).encode()


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


def _import_id(response, engine) -> int:
    """The upload's import: from its import check's address, or, where a clean first file went
    straight home (a trade before the rate table is Scope's gap, not his: 1325), the latest."""
    assert response.status_code in (302, 303), response.text[:300]
    found = re.search(r"/imports/(\d+)", response.headers["location"])
    if found:
        return int(found.group(1))
    assert response.headers["location"] == "/"
    with make_session(engine) as sess:
        return sess.scalars(select(m.Import.id).order_by(m.Import.id.desc())).first()


def _rows(engine, import_id: int) -> list[tuple[m.Trip, str]]:
    """Each trip of the import with the source of its charge rows (one source per trip)."""
    with make_session(engine) as sess:
        trips = sess.scalars(
            select(m.Trip).where(m.Trip.import_id == import_id).order_by(m.Trip.trading_day)
        ).all()
        out = []
        for trip in trips:
            sources = {
                c.source
                for c in sess.scalars(
                    select(m.TripCharge).where(m.TripCharge.trip_row_id == trip.id)
                )
            }
            out.append((trip, "/".join(sorted(sources)) or "no rows"))
        return out


def _priced(rows):
    return [(t, src) for t, src in rows if t.trading_day >= TABLE_STARTS]


def test_a_fresh_upload_stores_calculated_charges_for_trades_from_oct_2024(client, engine):
    rows = _rows(engine, _import_id(upload(client, content=FILE, name=NAME), engine))
    priced = _priced(rows)
    assert priced
    assert [src for _, src in priced] == ["calculated"] * len(priced)


def test_a_calculated_trade_nets_less_than_gross_by_exactly_its_fees(client, engine):
    rows = _rows(engine, _import_id(upload(client, content=FILE, name=NAME), engine))
    priced = _priced(rows)
    assert priced
    for trip, _ in priced:
        assert trip.fees > 0
        assert trip.net < trip.gross
        assert trip.net == trip.gross - trip.fees


def test_a_trade_before_oct_2024_is_not_priced_and_stays_gross(client, engine):
    rows = _rows(engine, _import_id(upload(client, content=FILE, name=NAME), engine))
    before = [(t, src) for t, src in rows if t.trading_day == BEFORE]
    assert len(before) == 1
    trip, source = before[0]
    assert source == "not_priced"
    assert trip.net == trip.gross


def test_home_after_a_fresh_upload_drops_the_gross_sentence(client, engine):
    _import_id(upload(client, content=FILE, name=NAME), engine)
    page = client.get("/mirror")  # Scope home; "/" never carried the sentence
    assert page.status_code == 200
    assert "Counted from your file" in page.text  # the verdict page itself, not an empty state
    assert GROSS_LINE not in page.text


def test_a_re_read_stores_calculated_charges_for_the_new_import_version(
    client, engine, monkeypatch
):
    first = _import_id(
        upload_older(client, monkeypatch, content=FILE, logic=False, name=NAME), engine
    )
    response = read_again(client, first)
    second = _import_id(response, engine)
    assert second != first
    with make_session(engine) as sess:
        assert sess.get(m.Import, second).version_no == sess.get(m.Import, first).version_no + 1
    priced = _priced(_rows(engine, second))
    assert priced
    assert [src for _, src in priced] == ["calculated"] * len(priced)


# ---- the words beside the figure: when each line shows (the signed words are pinned below)


def _file(*days: str) -> bytes:
    return (
        "\n".join([HEADER, *(row for day in days for row in _round_trip(day, 10))]) + "\n"
    ).encode()


def _home_words(client, content: bytes) -> str:
    assert upload(client, content=content, name=NAME).status_code in (302, 303)
    page = client.get("/mirror")
    assert page.status_code == 200
    return words(page.text)


def test_one_trade_before_the_table_is_counted_in_the_singular(client):
    assert charges_words.BEFORE_TABLE_ONE.replace(
        "{day}", charges_words.table_start()
    ) in _home_words(client, FILE)


def test_several_trades_before_the_table_are_counted_in_the_plural(client):
    seen = _home_words(client, _file("2024-09-27", BEFORE, "2024-10-01"))
    tail = charges_words.BEFORE_TABLE_MANY.replace("{day}", charges_words.table_start()).split(
        "{n}"
    )[1]
    assert f"2{tail}" in seen
    assert charges_words.BEFORE_TABLE_ONE.replace("{day}", charges_words.table_start()) not in seen


def test_no_trade_before_the_table_says_nothing_about_it(client):
    seen = _home_words(client, _file("2024-10-01", "2024-10-02", "2024-10-03"))
    assert "so its charges aren't included" not in seen
    assert "so their charges aren't included" not in seen
    assert charges_words.CALCULATED_LINE.split("{rupees}")[0] in seen


def test_a_dhan_upload_says_more_orders_cost_more(client):
    assert charges_words.DHAN_ORDERS in _home_words(client, FILE)


def test_what_we_read_says_the_charges_were_calculated(client, engine):
    _import_id(upload(client, content=FILE, name=NAME), engine)
    page = client.get("/mirror/fact/unread")
    assert page.status_code == 200
    assert charges_words.WHAT_WE_READ in words(page.text)


# ---- the signed words (D9 signed 30 Nov) and one rupee total, typed here and never read back
# ---- from charges_words or from the program's output

# The two priced WIDGETOIL trades, by hand. MCX options, so each rate is on the premium:
# 100 x 52.00 = 5200 bought, 100 x 57.00 = 5700 sold. rates.yaml MCX_OPT from 1 Oct 2024:
# exchange 0.000418 both sides, SEBI 0.000001 both sides, stamp 0.00003 buy, CTT 0.0005 sell,
# GST 0.18 on exchange + SEBI. Dhan options: 20 per order, GST 0.18 on it too (3.60).
#   buy:  exchange 2.1736, SEBI 0.0052, stamp 0.156, brokerage 20, GST 3.60
#         + 0.18 x (2.1736 + 0.0052) = 0.392184                          -> 26.326984
#   sell: exchange 2.3826, SEBI 0.0057, CTT 2.85, brokerage 20, GST 3.60
#         + 0.18 x (2.3826 + 0.0057) = 0.429894                          -> 29.268194
#   one trade 26.326984 + 29.268194 = 55.595178; two trades = 111.190356.
# The trade of 30 Sep adds nothing. The page prints them as its result before less after,
# each cut toward zero: 3 x 500 = +1,500, less 1,500 - 111.190356 = 1,388.809644 cut to
# +1,388, is 112.
TWO_TRADES_CHARGES = Decimal("111.190356")


def _as_read(html_text: str) -> str:
    """The page's words, with the figure's own span closed up against its full stop."""
    return words(re.sub(r'<span class="num">(.*?)</span>', r"\1", html_text, flags=re.DOTALL))


def _home_as_read(client, content: bytes) -> str:
    assert upload(client, content=content, name=NAME).status_code in (302, 303)
    page = client.get("/mirror")
    assert page.status_code == 200
    return _as_read(page.text)


def test_the_two_priced_trades_carry_the_charges_worked_by_hand(client, engine):
    rows = _rows(engine, _import_id(upload(client, content=FILE, name=NAME), engine))
    assert sum((t.fees for t, _ in _priced(rows)), Decimal(0)) == TWO_TRADES_CHARGES


def test_home_says_the_signed_sentences_and_the_hand_worked_rupees(client):
    seen = _home_as_read(client, FILE)
    assert "Charges (calculated, not from your broker): ₹112." in seen
    # Reworded by 1205 from the signed "has no charges counted", then by TICKET-1504 to say
    # "opened before"; for D9.
    assert (
        "1 trade was opened before 01 Oct 2024, so its charges aren't included: the rates start "
        "that day."
    ) in seen
    assert (
        "If you placed more than one order to open or close a trade, your brokerage is "
        "higher than shown."
    ) in seen


def test_home_says_the_signed_plural_sentence(client):
    seen = _home_as_read(client, _file("2024-09-27", BEFORE, "2024-10-01"))
    assert (
        "2 trades were opened before 01 Oct 2024, so their charges aren't included: the rates "
        "start that day."
    ) in seen


def test_what_we_read_says_the_signed_answer(client, engine):
    _import_id(upload(client, content=FILE, name=NAME), engine)
    page = client.get("/mirror/fact/unread")
    assert page.status_code == 200
    assert "Charges in the file no — calculated, not from your broker" in _as_read(page.text)


def test_the_sample_keeps_its_gross_sentence(client):
    # Its trades are made up, so no charges are worked out on them (routes_upload._charges_for).
    page = client.get("/sample")
    assert page.status_code == 200
    seen = _as_read(page.text)
    assert "Counted from the sample file" in seen
    assert GROSS_LINE in seen
    assert "calculated, not from your broker" not in seen
