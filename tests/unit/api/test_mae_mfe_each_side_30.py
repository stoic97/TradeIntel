"""TICKET-1355 gate 2: "each side needs its own 30 trades" is asserted on the rendered page.

TICKET-1312's gate line 3, with the founder's ruling of 19 Dec: the 30-trade minimum for the
winners' median MAE and MFE and the one for the losers' are separate. 1312 pinned it on the built
line (tests/unit/api/test_mae_mfe.py); these read the page a trader reads, /process, drawn by the
route and the template, over a record the page is made to read in place of his own.

The line sits on Your process (the Execution row), not on a day's chart: the day chart carries only
each trade's own figures. Every trade here is made up, and every figure is worked by hand:

* A winner nets +50, was held 60 minutes, went 5 points against and 60 his way.
* A loser nets -50, was held 60 minutes, went 40 points against and 15 his way.
* Every trade is NIFTY and closes the day it opens, so each is in the record Your process reads.
* All the winners are alike and all the losers are alike, so each median is the one value
  (winners 5 and 60, losers 40 and 15) whatever the count: no figure is worked from the code.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from html import unescape
from zoneinfo import ZoneInfo

from services.production.api import process as P
from services.production.api import process_bars
from services.production.api import routes_mirror as RM
from services.production.api import routes_process as RP
from services.production.api import scope_facts as SF
from services.production.mirror import metrics as mx
from services.shared.schemas import scope_v1 as s
from tests.helpers.upload import DUPES, upload

IST = ZoneInfo("Asia/Kolkata")
D = Decimal


def trip(tid: str, net: str, i: int) -> mx.Trip:
    entry = datetime(2026, 3, 2, 9, 30, tzinfo=IST) + timedelta(days=i // 5)
    leave = entry + timedelta(minutes=60)
    return mx.Trip(
        trip_id=tid,
        symbol="NIFTY",
        trading_day=entry.date().isoformat(),
        entry_ts=entry,
        exit_ts=leave,
        holding_seconds=3600,
        net=D(net),
        lots=1,
        risk_unit_source=s.RiskUnitSourceV1.PREMIUM_PAID,
        is_option=True,
        lines=(mx.TradeLine("NIFTY", "OPT", "Buy", 1, None, None, D(net)),),
    )


def record(winners: int, losers: int):
    won = [trip(f"w{i}", "50", i) for i in range(winners)]
    lost = [trip(f"l{i}", "-50", i) for i in range(losers)]
    figures = {t.trip_id: P.Bars("NIFTY", D(60), D(1), None, D(5)) for t in won}
    figures.update({t.trip_id: P.Bars("NIFTY", D(15), D(-1), None, D(40)) for t in lost})
    return won + lost, figures


TOO_FEW_BOTH = (
    "In NIFTY, while open, your winners: 1 trade, too few; your losers: 29 trades, too few."
)
UNITS = "in the underlying's points, not your option's price."
ONLY_LOSERS = (
    "In NIFTY, while open, your losers went a median 40 points against you (MAE) and 15 points "
    f"your way (MFE), {UNITS} Your winners: 29 trades, too few."
)
ONLY_WINNERS = (
    "In NIFTY, while open, your winners went a median 5 points against you (MAE) and 60 points "
    f"your way (MFE), {UNITS} Your losers: 29 trades, too few."
)
BOTH = (
    "In NIFTY, while open, your winners went a median 5 points against you (MAE) and 60 points "
    f"your way (MFE); your losers went 40 points against you and 15 points your way, {UNITS}"
)


def text_of(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def excursion_on_the_page(client, monkeypatch, winners: int, losers: int) -> str:
    """The excursion paragraph of /process, drawn over ``winners`` and ``losers`` trades in place
    of his own. '' when the page draws none."""
    assert upload(client, DUPES / "clean.csv").status_code < 400  # an import to stand on
    trips, figures = record(winners, losers)
    real = RM.load_record

    def load_record(request):
        early, got = real(request)
        if early is not None:
            return early, got
        _trips, imp, _context = got
        return None, (trips, imp, SF.record_context(trips))

    monkeypatch.setattr(RP, "load_record", load_record)
    monkeypatch.setattr(process_bars, "stored", lambda _sess, _import_id: figures)
    page = client.get("/process")
    assert page.status_code == 200
    row = page.text.split('id="execution"')[1].split("</section>")[0]
    lines = [
        text_of(p) for p in re.findall(r"<p class=\"body process__line\">(.*?)</p>", row, re.S)
    ]
    mine = [ln for ln in lines if ln.startswith("In NIFTY, while open,")]
    assert len(mine) <= 1, mine
    return mine[0] if mine else ""


def test_30_winners_and_30_losers_draw_both_medians(client, monkeypatch):
    assert excursion_on_the_page(client, monkeypatch, 30, 30) == BOTH


def test_29_winners_and_30_losers_draw_only_the_losers_median(client, monkeypatch):
    assert excursion_on_the_page(client, monkeypatch, 29, 30) == ONLY_LOSERS


def test_30_winners_and_29_losers_draw_only_the_winners_median(client, monkeypatch):
    assert excursion_on_the_page(client, monkeypatch, 30, 29) == ONLY_WINNERS


def test_1_winner_and_29_losers_draw_no_median_for_either(client, monkeypatch):
    drawn = excursion_on_the_page(client, monkeypatch, 1, 29)
    assert drawn == TOO_FEW_BOTH and "median" not in drawn
