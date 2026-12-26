"""On a record whose charges come from the rate table, "Where the money went" prints
the charges in all beside the cost drag, and its printed lines add up.

Before charges, then every printed charge line, comes to the printed After charges, to the rupee.
Each figure is rounded once, from one place: Before and After are cut as every rupee figure is,
the charges in all is their difference, and the charge lines are that total shared out so the
fewest lines move a rupee (largest remainder).

A made-up waterfall of seven rate-table charges, worked by hand:

    before charges          +1,000.40   printed +₹1,000 (cut toward zero)
    Brokerage                  80.60    cut 80, remainder .60
    GST                        16.70    cut 16, remainder .70
    Exchange transaction       13.55    cut 13, remainder .55
    CTT                         7.45    cut  7, remainder .45
    Stamp duty                  0.40    cut  0, remainder .40
    SEBI fee                    0.30    cut  0, remainder .30
    IPFT                        0.20    cut  0, remainder .20
    charges in all            119.20
    after charges             +881.20   printed +₹881

    Each line cut alone: 1,000 - 80 - 16 - 13 - 7 - 0 - 0 - 0 = 884, three rupees off 881.
    The charges in all as printed: 1,000 - 881 = 119. The cuts come to 116, three short, so
    the three largest remainders take a rupee each: GST (.70) 17, Brokerage (.60) 81,
    Exchange (.55) 14. Printed lines: 81, 17, 14, 7, 0, 0, 0 = 119, and 1,000 - 119 = 881.

The words are new, for D9 on the ticket: "Charges in all: ₹T." Before charges is printed on its
own line just above, so the total does not repeat it.
"""

from __future__ import annotations

import html as entities
import re
from decimal import Decimal as D
from pathlib import Path

from services.production.api import charges_view
from services.production.charges import waterfall as W
from tests.helpers.upload import upload

TRADE_LEVEL = Path("data/fixtures/duplicates/clean.csv")  # made up; Dhan's trade-level shape
TOTAL = "Charges in all: {total}."

STEPS = (
    ("BROKERAGE", "Brokerage", "80.60"),
    ("GST", "GST", "16.70"),
    ("EXCHANGE", "Exchange transaction charges", "13.55"),
    ("CTT", "CTT", "7.45"),
    ("STAMP", "Stamp duty", "0.40"),
    ("SEBI", "SEBI fee", "0.30"),
    ("IPFT", "IPFT (investor protection fund charge)", "0.20"),
)


def _seven() -> W.Waterfall:
    steps = tuple(W.Step(k, n, D(a), frozenset({"t1"})) for k, n, a in STEPS)
    return W.Waterfall(D("1000.40"), steps, D("881.20"), ("t1",), 0)


def test_the_charge_lines_are_the_total_shared_out_so_they_add_up():
    got = charges_view.view(_seven(), {})
    # Worked by hand above: 81, 17, 14, 7, 0, 0, 0, each stepping the result down.
    assert [r["stepped"] for r in got["rows"]] == [-81, -17, -14, -7, 0, 0, 0]
    assert got["total"] == 119


def test_the_chart_names_each_charge_as_the_line_prints_it():
    svg = str(charges_view.view(_seven(), {})["svg"])
    assert "<title>GST: −₹17</title>" in svg
    assert "<title>Brokerage: −₹81</title>" in svg


def _figure(text: str) -> int:
    """A printed rupee figure as a whole number: +₹1,000 / −₹73 / ₹0."""
    sign = -1 if text.startswith("−") else 1
    return sign * int(re.sub(r"[^0-9]", "", text))


def _plain(html: str) -> str:
    """The page as read: a figure's own span is part of its sentence, other tags break words."""
    inline = re.sub(r"</?span[^>]*>", "", html)
    return re.sub(r"\s+", " ", entities.unescape(re.sub(r"<[^>]+>", " ", inline)))


def test_a_rate_table_record_prints_the_charges_in_all_and_its_lines_add_up(client):
    assert upload(client, TRADE_LEVEL).status_code == 303
    html = client.get("/mirror/fact/charges").text
    start = html.index('class="wf-steps"')
    steps = html[start : html.index("</ol>", start)]
    printed = [_figure(n) for n in re.findall(r'class="num[^"]*">([^<]+)</span>', steps)]
    before, lines, after = printed[0], printed[1:-1], printed[-1]
    assert len(lines) > 1  # a rate-table record: one line per charge
    # The printed-sum rule: Before charges plus every printed line is After charges.
    assert before + sum(lines) == after
    # The charges in all, beside the cost drag, is Before less After as printed.
    total = before - after
    words = _plain(html)
    assert "Cost drag:" in words
    assert TOTAL.format(total=f"₹{total:,}") in words
    # The total stands alone: "before charges." never follows it on its line.
    drag = html[html.index('class="body wf-drag"') :]
    line = _plain(drag[: drag.index("</p>")])
    assert "before charges." not in line[line.index("Charges in all:") :]


def test_the_new_words_name_no_cause():
    lowered = TOTAL.lower()
    for cause in ("because", "overcharg", "wrong", "mistake", "error", "should"):
        assert cause not in lowered, cause
