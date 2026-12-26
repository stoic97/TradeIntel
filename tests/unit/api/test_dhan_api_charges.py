"""A Dhan connection keeps Dhan's own charges on every trade, as the Trade History API gives them.

Dhan's ``/v2/trades/{from}/{to}/{page}`` sends six charge fields on each trade: ``brokerageCharges``,
``stt``, ``exchangeTransactionCharges``, ``sebiTax``, ``stampDuty`` and ``serviceTax`` (GST).
They are kept with the trade, never worked out again from the rate table. A trade Dhan sends
with none of them (every field absent or zero) is worked out from the rate table, and the
charges step says how many trades that was. On a day his Global Transactions file also covers,
the Global row's charges win, as they did before.

Every trade, file and token here is made up; a fake Dhan stands in for Dhan. Worked by hand,
before any run:

    7 Apr, NIFTY 09 APR 23100 CALL, 65 units, Dhan's charges on each trade:
                     brokerage   STT   exchange   SEBI   stamp    GST    trade's total
      BUY  09:30 @ 50.00  20.00  0.00     1.15    0.01    0.10    3.81       25.07
      SELL 10:15 @ 61.00  20.00  3.97     1.41    0.01    0.00    3.86       29.25
      the day's charges                                                      54.32
      before charges  (61.00 - 50.00) x 65 = +715.00
      after charges   715.00 - 54.32       = +660.68

    8 Apr, the same contract, Dhan sends every charge field as 0:
      BUY  09:20 @ 40.00, SELL 09:50 @ 42.00: before charges (42.00 - 40.00) x 65 = +130.00
      one trade, worked out from the rate table.

    Global Transactions, 7 Apr, the 23100 CE: 5.00 + 0.90 + 2.00 + 0.01 + 0.09 + 2.00 + 0.00
      = 10.00. With the fetch above for that day, the day keeps 10.00, not 54.32.
"""

from __future__ import annotations

import html as entities
import re
from decimal import Decimal as D

from sqlalchemy import select

from services.production.accounts import dhan_trades as dt
from services.production.charges import record
from services.production.charges import waterfall as W
from services.production.ctr.adapters import dhan_tradebook
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.dhan_fake import FakeDhan, api_trade, made_up_token
from tests.helpers.dhan_joined_files import global_file
from tests.helpers.form_token import token_for
from tests.helpers.upload import upload

DHAN_ID = "1000000001"
OWN_FROM_CONNECTION = "Dhan's own charges, from your connection"
FELL_BACK_ONE = (
    "1 trade came from Dhan with no charges, so Scope worked out its charges from the "
    "published rates."
)


def _fill(n: int, ts: str, side: str, price: float, charges: tuple[float, ...]) -> dict:
    """A made-up fill of NIFTY 09 APR 23100 CALL, 65 units, as Dhan's Trade History sends it,
    with its charges: brokerage, STT, exchange, SEBI, stamp duty, GST."""
    fill = api_trade(n, ts, side, 65, price)
    brokerage, stt, exchange, sebi, stamp, gst = charges
    fill.update(
        exchangeSegment="NSE_FNO",
        instrument="OPTIDX",
        customSymbol="NIFTY 09 APR 23100 CALL",
        securityId="434343",
        drvExpiryDate="2026-04-09",
        drvStrikePrice=23100.0,
        brokerageCharges=brokerage,
        stt=stt,
        exchangeTransactionCharges=exchange,
        sebiTax=sebi,
        stampDuty=stamp,
        serviceTax=gst,
    )
    return fill


NONE_SENT = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
CHARGED_7_APR = [
    _fill(71, "2026-04-07 09:30:00", "BUY", 50.00, (20.00, 0.00, 1.15, 0.01, 0.10, 3.81)),
    _fill(72, "2026-04-07 10:15:00", "SELL", 61.00, (20.00, 3.97, 1.41, 0.01, 0.00, 3.86)),
]
UNCHARGED_8_APR = [
    _fill(81, "2026-04-08 09:20:00", "BUY", 40.00, NONE_SENT),
    _fill(82, "2026-04-08 09:50:00", "SELL", 42.00, NONE_SENT),
]

GLOBAL_7_APR = global_file(
    [
        ("07 Apr 2026 00:00:00", "OPT NIFTY 09 Apr 2026 23100 CE", "NSE", "700002", "65",
         "3250.00", "65", "3900.00", "5.00", "0.90", "2.00", "0.01", "0.09", "2.00", "0.00",
         "640.00"),
    ]
)  # fmt: skip


def _connect_and_sync(client, fake: FakeDhan):
    client.app.state.dhan_transport = fake
    answer = client.post(
        "/connect/dhan",
        data={
            "csrf_token": token_for(client),
            "client_id": DHAN_ID,
            "token": made_up_token(DHAN_ID),
            "agree": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    client.get("/connect/dhan/sync", follow_redirects=False)  # runs the job
    return client.get("/connect/dhan/sync", follow_redirects=False)


def _latest(sess) -> m.Import:
    imp = sess.scalars(
        select(m.Import).join(m.Trip, m.Trip.import_id == m.Import.id).order_by(m.Import.id.desc())
    ).first()
    assert imp is not None, "he has a record"
    return imp


def _by_day(engine) -> dict[str, list[tuple[D, str]]]:
    """His current record's trips by trading day: each one's charges and their source."""
    with make_session(engine) as sess:
        imp = _latest(sess)
        trips = sess.scalars(select(m.Trip).where(m.Trip.import_id == imp.id)).all()
        sources = {
            c.trip_row_id: c.source
            for c in sess.scalars(select(m.TripCharge).where(m.TripCharge.import_id == imp.id))
        }
        out: dict[str, list[tuple[D, str]]] = {}
        for t in sorted(trips, key=lambda t: (t.trading_day, t.entry_ts)):
            out.setdefault(t.trading_day, []).append((D(t.fees), sources[t.id]))
        return out


def words(html: str) -> str:
    html = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", html, flags=re.DOTALL)
    html = re.sub(r"</?(span|a)\b[^>]*>", "", html)
    return entities.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


# ---------- gate 1: each fetched trade keeps its own charges ----------


def test_each_fetched_trade_keeps_dhans_own_charges():
    """The fetch, read as the record reads it: 25.07 on the buy and 29.25 on the sell, as Dhan
    gave them; the 8 Apr trades, sent with every field 0, carry none."""
    text = dt.to_tradebook(CHARGED_7_APR + UNCHARGED_8_APR)
    parsed = dhan_tradebook.parse(text.splitlines(), trader_id="t", raw_hash="a" * 64)
    assert not parsed.rejected
    by_time = {
        f.ts.strftime("%m-%d %H:%M"): parsed.fill_charges.get(f.fill_id) for f in parsed.fills
    }
    assert by_time == {
        "04-07 09:30": D("25.07"),
        "04-07 10:15": D("29.25"),
        "04-08 09:20": None,
        "04-08 09:50": None,
    }


def test_a_synced_record_is_after_dhans_own_charges(client, engine):
    """7 Apr: one trip, 54.32, Dhan's own (source "statement"). 8 Apr: from the rate table."""
    _connect_and_sync(client, FakeDhan(CHARGED_7_APR + UNCHARGED_8_APR))
    got = _by_day(engine)
    assert got["2026-04-07"] == [(D("54.32"), "statement")]
    [(_fees, source)] = got["2026-04-08"]
    assert source == "calculated"
    with make_session(engine) as sess:
        imp = _latest(sess)
        net = sess.scalars(
            select(m.Trip.net).where(m.Trip.import_id == imp.id, m.Trip.trading_day == "2026-04-07")
        ).one()
    assert D(net) == D("660.68")


def test_the_connectors_docstring_no_longer_says_charges_are_dropped():
    assert "are not carried" not in (dt.__doc__ or "")


# ---------- gate 2: labelled as Dhan's own, from his connection; the rest counted ----------


def test_a_connected_record_names_dhans_own_charges_from_his_connection(client, engine):
    _connect_and_sync(client, FakeDhan(CHARGED_7_APR + UNCHARGED_8_APR))
    with make_session(engine) as sess:
        imp = _latest(sess)
        assert record.own_charges(sess, imp) == "connection"
        trader = sess.get(m.Trader, imp.trader_id)
        wf = W.build(W.load(sess, trader, imp), None)
        imp_id = imp.id
    own = [s for s in wf.steps if s.name == OWN_FROM_CONNECTION]
    assert [s.amount for s in own] == [D("54.32")]
    page = words(client.get(f"/imports/{imp_id}/charges").text)
    assert f"{OWN_FROM_CONNECTION} ₹54 " in page
    assert FELL_BACK_ONE in page


def test_a_connection_whose_trades_all_carry_charges_counts_none_worked_out(client, engine):
    _connect_and_sync(client, FakeDhan(CHARGED_7_APR))
    with make_session(engine) as sess:
        imp_id = _latest(sess).id
    page = words(client.get(f"/imports/{imp_id}/charges").text)
    assert OWN_FROM_CONNECTION in page
    assert "came from Dhan with no charges" not in page


def test_a_connection_that_sends_no_charges_keeps_the_rate_table(client, engine):
    """Dhan sends every field 0 on every trade: nothing is Dhan's own, as before."""
    _connect_and_sync(client, FakeDhan(UNCHARGED_8_APR))
    with make_session(engine) as sess:
        assert record.own_charges(sess, _latest(sess)) is None
    assert [s for _f, s in _by_day(engine)["2026-04-08"]] == ["calculated"]


# ---------- gate 3: a day the Global file covers keeps the Global row's charges ----------


def test_a_day_both_cover_keeps_the_global_rows_charges(client, engine):
    """Global says 10.00 for 7 Apr; the fetch says 54.32. The Global row wins: 10.00."""
    assert upload(client, content=GLOBAL_7_APR.encode(), name="global.csv").status_code == 303
    _connect_and_sync(client, FakeDhan(CHARGED_7_APR))
    assert _by_day(engine)["2026-04-07"] == [(D("10.00"), "statement")]


# ---------- gate 4: the printed-sum rule on a connected record ----------


def _figure(text: str) -> int:
    sign = -1 if text.startswith("−") else 1
    return sign * int(re.sub(r"[^0-9]", "", text))


def test_where_the_money_went_adds_up_for_a_connected_record(client, engine):
    _connect_and_sync(client, FakeDhan(CHARGED_7_APR + UNCHARGED_8_APR))
    html = client.get("/mirror/fact/charges").text
    start = html.index('class="wf-steps"')
    steps = html[start : html.index("</ol>", start)]
    assert entities.unescape(OWN_FROM_CONNECTION) in entities.unescape(steps)
    printed = [_figure(n) for n in re.findall(r'class="num[^"]*">([^<]+)</span>', steps)]
    before, lines, after = printed[0], printed[1:-1], printed[-1]
    assert before + sum(lines) == after


def test_the_count_says_the_records_unit_for_more_than_one():
    from services.production.api import charges_words
    from services.production.ctr.adapters import units

    assert charges_words.worked_out_line("Dhan", 0, units.TRADE) is None
    assert charges_words.worked_out_line("Dhan", 1, units.TRADE) == FELL_BACK_ONE
    assert charges_words.worked_out_line("Dhan", 1200, units.TRADE) == (
        "1,200 trades came from Dhan with no charges, so Scope worked out theirs from the "
        "published rates."
    )
    assert charges_words.worked_out_line("Dhan", 2, units.CONTRACT_DAY).startswith(
        "2 contract-days came from Dhan"
    )
