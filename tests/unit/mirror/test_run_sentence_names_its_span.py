"""TICKET-1118: the losing-run page's sentence must not tie a multi-day run to one day.

The page asks "You lost N in a row on <day>. What do you remember?" under the run's
journal link. A run that crosses days used to name only its first day. Two invented
records, worked by hand here BEFORE the run (the dates and nets are made up):

Record ONE-DAY, all on 2026-05-12 (12 May 2026), in this order:
  +100, then seven losses -10 -20 -30 -40 -50 -60 -70, then +90.
  The longest losing run is the seven losses, all on 12 May 2026, so the days are one.
  The sentence keeps today's words: "You lost 7 in a row on 12 May 2026. What do you
  remember?"

Record TWO-DAY:
  2026-06-09: +100, then five losses -10 -20 -30 -40 -50.
  2026-06-10: two more losses -60 -70, then +80.
  The longest losing run is those seven in a row (5 on 09 Jun, 2 on 10 Jun), so its
  days are 09 Jun 2026 and 10 Jun 2026. The sentence names the span, in the words
  signed on TICKET-1118 (comment 17776, "from ... to ..."): "You lost 7 in a row from
  09 Jun 2026 to 10 Jun 2026. What do you remember?" The tests below pin that sentence
  as typed text, copied from the comment. The days are written by the product's one
  formatter (formatting.day).

Record STRADDLE (a year boundary): three losses on 2026-12-31, two on 2027-01-04, with
  a win each side; the run is five, the formatter gives "31 Dec 2026" and "04 Jan 2027".
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

from fastapi.testclient import TestClient

from services.production.accounts import auth
from services.production.accounts.consent import CURRENT as CONSENT_TEXT
from services.production.api import formatting
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s
from tests.helpers.form_token import token_for

RUN = "/mirror/fact/run"
ASKS = re.compile(r"You lost (\d+) in a row (.*?)\. What do you remember\?")

ONE_DAY = [
    ("2026-05-12", "09:20", 100),
    *[("2026-05-12", f"{10 + i}:00", -10 * (i + 1)) for i in range(7)],
    ("2026-05-12", "18:00", 90),
]
TWO_DAY = [
    ("2026-06-09", "09:20", 100),
    *[("2026-06-09", f"{11 + i}:00", -10 * (i + 1)) for i in range(5)],
    ("2026-06-10", "09:30", -60),
    ("2026-06-10", "10:30", -70),
    ("2026-06-10", "11:30", 80),
]
STRADDLE = [
    ("2026-12-31", "09:20", 100),
    ("2026-12-31", "10:00", -10),
    ("2026-12-31", "11:00", -20),
    ("2026-12-31", "12:00", -30),
    ("2027-01-04", "09:30", -40),
    ("2027-01-04", "10:30", -50),
    ("2027-01-04", "11:30", 80),
]


def text_of(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").split())


def _signed_in(engine, record) -> TestClient:
    """A trader whose whole history is `record`, with a journal for every day in it, so the
    page shows the sentence under the journal link."""
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name="Synthetic",
            login_id="syn",
            password_hash=auth.hash_password("a-long-enough-password"),
            created_at=datetime.now(UTC),
            development_data=True,
        )
        sess.add(trader)
        sess.flush()
        raw = m.RawFile(
            trader_id=trader.id,
            sha256="e" * 64,
            original_name="s.csv",
            size=1,
            stored_path="/tmp/s",
            uploaded_at=datetime.now(UTC),
        )
        sess.add(raw)
        sess.flush()
        imp = m.Import(
            trader_id=trader.id,
            raw_file_id=raw.id,
            source_account="A",
            adapter_id="dhan_tradebook_v1",
            adapter_version="1",
            filemap_version="1",
            code_version="fixturesha",
            outcome=s.ImportOutcome.ACCEPTED_PARTIAL_FIELDS,
            rows_in=len(record),
            rows_parsed=len(record),
            rows_excluded=0,
            fees_available=False,
            version_no=1,
            trips_reconstructed=len(record),
            trips_refused=0,
            density_default_unit="day",
            created_at=datetime.now(UTC),
        )
        sess.add(imp)
        sess.flush()
        for n, (day, at, net) in enumerate(record):
            entry = datetime.fromisoformat(f"{day}T{at}:00+05:30")
            sess.add(
                m.Trip(
                    import_id=imp.id,
                    trip_id=f"s{n:02d}",
                    trading_day=day,
                    exchange="MCX",
                    symbol="WIDGETOIL",
                    segment="OPT",
                    direction="LONG",
                    entry_ts=entry,
                    exit_ts=entry.replace(minute=entry.minute + 10),
                    quantity=100,
                    entry_price=Decimal(100),
                    exit_price=Decimal(100),
                    gross=Decimal(net),
                    fees=Decimal(0),
                    net=Decimal(net),
                    fees_available=False,
                    risk_unit_source=s.RiskUnitSourceV1.DECLARED_BUDGET,
                )
            )
        for day in sorted({d for d, _, _ in record}):
            sess.add(
                m.Journal(
                    trader_id=trader.id,
                    import_id=imp.id,
                    unit=s.JournalUnit.DAY,
                    period_start=day,
                    period_end=day,
                    version_no=1,
                    generated_at=datetime.now(UTC),
                    trip_ids="[]",
                    sections="{}",
                )
            )
        sess.add(
            m.ConsentEvent(
                trader_id=trader.id,
                purpose=s.ConsentPurpose.DIAGNOSIS,
                scope="v1",
                terms_version=CONSENT_TEXT.version,
                granted=True,
                at=datetime.now(UTC),
                method="web",
                wording_shown="x" * 100,
            )
        )
        sess.commit()
    client = TestClient(create_app())
    csrf = token_for(client)
    client.post(
        "/login",
        data={"login_id": "syn", "password": "a-long-enough-password", "csrf_token": csrf},
        follow_redirects=False,
    )
    return client


def _page(engine, record) -> str:
    return text_of(_signed_in(engine, record).get(RUN).text)


def _asked(page: str) -> tuple[str, str]:
    found = ASKS.search(page)
    assert found, "the page asks what the trader remembers"
    return found.group(1), found.group(2)


def test_a_run_inside_one_day_keeps_todays_words(engine):
    page = _page(engine, ONE_DAY)
    assert "You lost 7 in a row on 12 May 2026. What do you remember?" in page
    assert _asked(page)[0] == "7"
    when = _asked(page)[1]
    assert when == f"on {formatting.day('2026-05-12')}"


def test_a_run_across_two_days_says_the_signed_words(engine):
    page = _page(engine, TWO_DAY)
    assert "You lost 7 in a row from 09 Jun 2026 to 10 Jun 2026. What do you remember?" in page
    count, when = _asked(page)
    assert count == "7"
    first, last = formatting.day("2026-06-09"), formatting.day("2026-06-10")
    assert when == f"from {first} to {last}"
    assert "in a row on 09 Jun 2026" not in page, "never 'on <one day>' for the whole run"
    assert "across" not in when


def test_a_span_over_a_year_boundary_reads_as_the_formatter_gives_it(engine):
    count, when = _asked(_page(engine, STRADDLE))
    assert count == "5"
    assert when == "from 31 Dec 2026 to 04 Jan 2027"


def test_the_journal_button_still_names_the_day_the_run_began(engine):
    """Not the sentence: the link opens the day the run began and names it. TICKET-1405: it
    reads "Open {day} ›", true whether it opens the Journal day or Scope's day page."""
    page = _page(engine, TWO_DAY)
    assert "Open 09 Jun 2026 ›" in page
    assert "Your journal for 09 Jun 2026" not in page
