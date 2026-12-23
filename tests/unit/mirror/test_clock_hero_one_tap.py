"""The UAT's path, through the routes: the clock hero under All books, its Crude options costliest
hour, the trades page that link opens, and The clock page with Book = Crude options chosen on the
report filter. All three print one figure.

The signed-in trader's record is read as the made-up two-book record of
tests/helpers/two_book_clock.py (hand-worked there): Crude options at 20:00 is 4
trades and prints -400 in every view.
"""

from __future__ import annotations

import re
from html import unescape

from services.production.api import formatting
from services.production.api import report_filter as RF
from services.production.mirror import loader
from tests.helpers.two_book_clock import CRUDE, CRUDE_20, TRIPS

HOUR_LINK = "/mirror/fact/clock/trades?book=Crude+options&amp;hour=20"


def _his_record_is_the_made_up_one(monkeypatch):
    real = loader.load_for

    def made_up(sess, trader, *args, **kwargs):
        _trips, imp = real(sess, trader, *args, **kwargs)
        return list(TRIPS), imp

    monkeypatch.setattr(loader, "load_for", made_up)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def test_the_hero_the_trades_it_opens_and_the_clock_with_crude_chosen_are_one_figure(
    client, monkeypatch
):
    _his_record_is_the_made_up_one(monkeypatch)
    hero = client.get("/scope/hero/clock").text
    figure = formatting.rupees(CRUDE_20)
    linked = re.findall(rf'<a [^>]*href="{re.escape(HOUR_LINK)}"[^>]*>(.*?)</a>', hero, re.S)
    assert figure in [_text(a).strip() for a in linked], "the hero prints the hour's figure"

    trades = _text(client.get(unescape(HOUR_LINK)).text)
    assert f"4 trades · {figure}" in trades

    client.get("/mirror/filter", params={"book": CRUDE, "next": "/mirror/fact/clock"})
    assert RF.COOKIE in client.cookies
    try:
        clock = _text(client.get("/mirror/fact/clock").text)
    finally:
        client.cookies.delete(RF.COOKIE)
    assert re.search(rf"20:00\D[^₹]*{re.escape(figure)}", clock), "The clock's 20:00 row"
