"""TICKET-1159 on Your numbers: once he has declared his trading capital on /budget, one line
under the record's top line sets what his trades made beside what the same capital would have
earned in a fixed deposit over the same dates. A fact, never a verdict; hidden with no capital.

The record is the synthetic spread tradebook (tests/helpers/spread_upload), worked by hand in
test_ticket_907_budget_page's header. Its six positions, net of charges:

    +1201.11769 (spread) +151.841696 -550.49989 +52.244906 +2.446511 +2.446511 = +859.597424
    printed as every rupee figure is, rounded once, half away from zero: ₹860 (.60, up)

First trade day 14 Oct 2026, last 16 Oct 2026: 2 calendar days. Capital ₹1,00,000 at 6.25%:
    exponent 4 x 2/365 = 0.0219178082...
    1.015625 ** 0.0219178082... = 1.000339875531...
    100000 x 0.000339875531... = 33.9875531694...  to the nearest rupee: ₹34

Pawan's ruling on the ticket (4 Dec 2026): the interest is a benchmark worked from a published
rate, not money anyone held, so it reads "about ₹34" (the page's own word for an approximate
figure, as on the worst-days share). His net is his own and exact: no "about" on it. The rate,
its source and the day it was read are on the page, in the same line. Pawan's review: "about"
means the nearest rupee, half up; every exact rupee figure is now rounded the same way, so his
net and the interest are rounded by one rule. Only the word "about" sets the interest apart.
"""

from __future__ import annotations

import re
from decimal import Decimal as D

import pytest

from services.production.api import formatting
from services.production.mirror import metrics as mx
from tests.helpers.form_token import token_for
from tests.helpers.spread_upload import tradebook
from tests.helpers.upload import upload

SENTENCE = (
    "From 14 Oct 2026 to 16 Oct 2026 your trades made ₹860. The same ₹1,00,000 in a "
    "fixed deposit at 6.25% would have earned about ₹34."
)
SOURCE = "That rate is SBI's one-year fixed deposit rate for the general public, read 03 Dec 2026."
NOT_NEAR = ("tuition", "business", "should", "better", "worse", "beat", "lost to")
NEAR = 400
"""Characters either side of the line that count as near it."""


def _declare(client, **extra):
    token = token_for(client)
    client.post(
        "/budget",
        data={
            "value": "400",
            "unit": "INR",
            "effective_from": "2026-10-14",
            "csrf_token": token,
            **extra,
        },
    )


def text(html: str) -> str:
    """The page's words with its tags taken out, so a figure in its span reads in its sentence."""
    return " ".join(re.sub(r"<[^>]+>", "", html).replace("&#39;", "'").split())


@pytest.fixture()
def loaded(client):
    assert upload(client, content=tradebook()).status_code == 303
    return client


def test_with_his_capital_declared_the_line_is_under_the_records_top_line(loaded):
    _declare(loaded, capital_amount="100000")
    page = text(loaded.get("/numbers").text)
    assert SENTENCE in page
    assert SENTENCE in page and page.index("trades, 14 Oct 2026 to 16 Oct 2026.") < page.index(
        SENTENCE
    ) < page.index("Your average winner")


def test_with_no_capital_declared_there_is_no_line(loaded):
    page = text(loaded.get("/numbers").text)
    assert "fixed deposit" not in page
    _declare(loaded)  # a limit in rupees, and no capital
    assert "fixed deposit" not in text(loaded.get("/numbers").text)


def test_the_latest_declaration_with_a_capital_is_the_one_read(loaded):
    _declare(loaded, capital_amount="50000")
    _declare(loaded, capital_amount="100000")
    _declare(loaded)  # a later one with no capital leaves the last capital told
    assert SENTENCE in text(loaded.get("/numbers").text)


def test_no_verdict_word_is_near_the_line(loaded):
    _declare(loaded, capital_amount="100000")
    page = text(loaded.get("/numbers").text)
    assert "fixed deposit" in page
    at = page.index("fixed deposit")
    near = page[max(0, at - NEAR) : at + NEAR].lower()
    assert [w for w in NOT_NEAR if w in near] == []
    assert "a year" not in near and "annual" not in near  # nothing annualised


def test_every_figure_in_the_line_goes_through_figure(loaded):
    _declare(loaded, capital_amount="100000")
    html = loaded.get("/numbers").text
    lines = [p for p in re.findall(r"<p[^>]*>.*?</p>", html, re.DOTALL) if "fixed deposit" in p]
    assert len(lines) == 1
    line = lines[0]
    # Each rupee figure is in the kit's number span; the rate and dates are written by filters.
    assert len(re.findall(r'<span class="num[^"]*">₹[\d,]+</span>', line)) == 3


def test_a_file_with_no_charges_says_before_charges_in_the_line(engine, client):
    token = token_for(client)
    client.post("/upload/demo", data={"csrf_token": token}, follow_redirects=False)
    _declare(client, capital_amount="100000")
    page = text(client.get("/numbers").text)
    assert re.search(
        r"From \d\d \w{3} \d{4} to \d\d \w{3} \d{4} your trades (made|lost) ₹[\d,]+ "
        r"before charges\. The same ₹1,00,000 in a fixed deposit at 6\.25% would have "
        r"earned about ₹[\d,]+\. " + re.escape(SOURCE),
        page,
    ), page[:600]


def test_the_interest_reads_as_about_and_his_net_does_not(loaded):
    _declare(loaded, capital_amount="100000")
    page = text(loaded.get("/numbers").text)
    # The fixture's interest, step by step, typed before the run:
    #   quarter growth 1 + 0.0625/4 = 1.015625
    #   exponent 4 x 2/365 = 0.0219178...
    #   1.015625 ** 0.0219178... = 1.00033988...
    #   x 1,00,000 = 33.9876
    #   nearest rupee, half up = 34 (a cut toward zero would print 33)
    assert "would have earned about ₹34." in page
    assert "made about" not in page and "lost about" not in page


def test_the_rate_its_source_and_its_read_date_follow_the_line(loaded):
    _declare(loaded, capital_amount="100000")
    page = text(loaded.get("/numbers").text)
    assert SENTENCE + " " + SOURCE in page


def _nearest(value):
    return getattr(formatting, "nearest_rupee", lambda v: "absent")(value)


def test_about_rounds_a_half_rupee_up():
    # Hand-worked, typed before the run: ₹8 at 200% a year for 365 days.
    #   quarter growth 1 + 2/4 = 1.5; exponent 4 x 365/365 = 4
    #   1.5 ** 4 = 5.0625; less 1 = 4.0625; x 8 = 32.5 exactly
    #   nearest rupee, half up = 33
    interest = mx.fixed_deposit_interest(D(8), D(200), 365)
    assert interest == D("32.5")
    assert _nearest(interest) == D(33)


def test_about_rounds_just_under_a_half_down():
    # Hand-worked, typed before the run: ₹39 at 6.25% a year for 365 days.
    #   quarter growth 1.015625; exponent 4
    #   1.015625 ** 4 = 1.063980162143707275390625; less 1 = 0.063980162143707275390625
    #   x 39 = 2.495226323604583740234375 (x.49...)
    #   nearest rupee = 2
    interest = mx.fixed_deposit_interest(D(39), D("6.25"), 365)
    assert interest == D("2.495226323604583740234375")
    assert _nearest(interest) == D(2)


def test_his_net_is_rounded_as_every_rupee_figure_is(loaded):
    # The net 859.597424 is printed ₹860, rounded once, half away from zero, as every rupee
    # figure on Your numbers is (.60 is over half, so up); no "about" on it.
    _declare(loaded, capital_amount="100000")
    assert "your trades made ₹860." in text(loaded.get("/numbers").text)
