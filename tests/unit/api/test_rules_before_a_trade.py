"""TICKET-1400: Before a trade, quiet until used, then a card of his notes and the trade each met;
its use counted for the team on /admin (epic 1395).

Gate (from the ticket, numbered as it numbers them):
1. With no note saved, Rules shows only the quiet link "Before a trade ›" (/rules/click).
2. Once he has one or more notes, a "Before a trade" card shows instead: "You noted {n}; {m} met
   the trade you opened next in that book. Your reason is never set beside a result.", then his
   newest four notes, each with its time, book and reason and either "→ {time} {instrument}"
   (the trade adherence.match_notes paired it with: his next trade in that book within 30
   minutes) or "no trade within 30 min"; "Add one ›".
3. No note is ever shown beside a result, a count of wins or a rupee figure (12 Nov).
4. The admin page counts, per week, how many traders saved at least one note before a trade,
   and how many notes met a trade. No trader is named there.

The record is tests.helpers.read_again.FILE (made up): six NIFTY option trades, opened at 09:30
and 10:00 India time on Tue 02, Wed 03 and Thu 04 Jan 2024. The five notes below are made up,
and what each meets is worked by hand from match_notes' rule (oldest note first, the first trade
in its book opened 0 to 30 minutes after it, a trade taken once; "Other" is any book):

  N1 02 Jan 09:20 NIFTY options, My setup      -> 09:30 (10 min)                       met
  N2 02 Jan 09:25 NIFTY options, Following ...  -> 09:30 taken by N1; 10:00 is 35 min   none
  N3 03 Jan 09:45 NIFTY options, News           -> 10:00 (15 min)                       met
  N4 04 Jan 09:50 Other, Against a move         -> 10:00 (10 min), Other is any book    met
  N5 04 Jan 11:00 NIFTY options, Other          -> no trade after 10:00 that day        none

So n = 5 and m = 3. The newest four, newest first: N5, N4, N3, N2 (N1 is not shown).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from services.production.api import admin_view
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.admin_page import add_trader, admin_client, admin_page_app
from tests.helpers.no_claims import NEVER_USED
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words

IST = timedelta(hours=5, minutes=30)

# (day, India clock, book, reason), as worked in the docstring.
NOTES = (
    ("2024-01-02", "09:20", "NIFTY options", "My setup"),
    ("2024-01-02", "09:25", "NIFTY options", "Following a move"),
    ("2024-01-03", "09:45", "NIFTY options", "News"),
    ("2024-01-04", "09:50", "Other", "Against a move"),
    ("2024-01-04", "11:00", "NIFTY options", "Other"),
)

# The trade's name and clock as the day page /mirror/day/2024-01-04 lists them ("NIFTY 20000 CE ·
# 09:30 to 09:40"): the card names a trade as that page does (checked below, not assumed).
TRADE = "NIFTY 20000 CE"


def words(page: str) -> str:
    return re.sub(r"\s+", " ", _words(page).replace(" .", ".").replace(" ;", ";")).strip()


def _at(day: str, clock: str) -> datetime:
    local = datetime.fromisoformat(f"{day}T{clock}:00")
    return (local - IST).replace(tzinfo=UTC)


def _notes(engine, notes=NOTES, trader_id: int | None = None) -> None:
    with make_session(engine) as sess:
        who = trader_id or sess.scalars(select(m.Trader.id)).one()
        for day, clock, book, reason in notes:
            sess.add(
                m.PreTradeNote(trader_id=who, book=book, reason=reason, entered_at=_at(day, clock))
            )
        sess.commit()


def _block(page: str, name: str) -> str | None:
    found = re.search(rf'<section[^>]*data-block="{name}"[^>]*>.*?</section>', page, re.DOTALL)
    return found.group(0) if found else None


def _more(page: str) -> dict[str, str]:
    nav = re.search(r'<nav[^>]*class="[^"]*rx-more[^"]*".*?</nav>', page, re.DOTALL)
    assert nav, "no quiet links"
    return {
        words(text): href
        for href, text in re.findall(r'<a[^>]*href="([^"]*)"[^>]*>(.*?)</a>', nav.group(0))
    }


def _rows(card: str) -> list[str]:
    return [words(li) for li in re.findall(r"<li[^>]*>.*?</li>", card, re.DOTALL)]


# ---------- gate 1: quiet until used ----------


def test_with_no_note_only_the_quiet_link_shows(client, engine):
    send(client)
    page = client.get("/rules").text
    assert _more(page)["Before a trade ›"] == "/rules/click"
    assert _block(page, "notes") is None
    assert "You noted" not in words(page)


# ---------- gate 2: the card ----------


def test_once_he_has_a_note_the_card_shows_instead_of_the_link(client, engine):
    send(client)
    _notes(engine)
    page = client.get("/rules").text
    assert "Before a trade ›" not in _more(page)
    card = _block(page, "notes")
    assert card
    said = words(card)
    assert "Before a trade" in said
    assert (
        "You noted 5; 3 met the trade you opened next in that book. "
        "Your reason is never set beside a result." in said
    )
    add = re.search(r'<a[^>]*href="([^"]*)"[^>]*>\s*Add one ›\s*</a>', card)
    assert add and add.group(1) == "/rules/click"


def test_the_card_lists_his_newest_four_each_with_the_trade_it_met(client, engine):
    send(client)
    _notes(engine)
    rows = _rows(_block(client.get("/rules").text, "notes"))
    assert rows == [
        "04 Jan 2024, 11:00 · NIFTY options · Other no trade within 30 min",
        f"04 Jan 2024, 09:50 · Other · Against a move → 10:00 {TRADE}",
        f"03 Jan 2024, 09:45 · NIFTY options · News → 10:00 {TRADE}",
        "02 Jan 2024, 09:25 · NIFTY options · Following a move no trade within 30 min",
    ]


def test_the_trade_a_note_met_opens_its_day(client, engine):
    """A matched trade is named as the day page names it, and opens that day."""
    send(client)
    _notes(engine)
    card = _block(client.get("/rules").text, "notes")
    met = re.findall(r'<a[^>]*href="([^"]*)"[^>]*>\s*→\s*10:00 ([^<]*)</a>', card)
    assert met == [("/mirror/day/2024-01-04", TRADE), ("/mirror/day/2024-01-03", TRADE)]
    assert f"{TRADE} · 10:00 to 10:10" in words(client.get("/mirror/day/2024-01-04").text)


def test_one_note_with_no_trade_yet(client, engine):
    send(client)
    _notes(engine, notes=(("2024-01-04", "11:00", "NIFTY options", "News"),))
    said = words(_block(client.get("/rules").text, "notes"))
    assert "You noted 1; 0 met the trade you opened next in that book." in said
    assert "no trade within 30 min" in said


# ---------- gate 3: never beside a result ----------


def test_no_note_is_set_beside_a_result_a_win_count_or_rupees(client, engine):
    send(client)
    _notes(engine)
    card = _block(client.get("/rules").text, "notes")
    said = words(card)
    assert "₹" not in said
    for result_word in ("won", "win", "wins", "lost", "loss", "profit", "P&L", "net", "kept"):
        assert not re.search(rf"\b{re.escape(result_word)}\b", said, re.IGNORECASE), result_word
    assert not re.search(r"[+−-]\s?\d", said), said  # no signed figure
    assert "num--" not in card  # no toned (result) figure
    for never in NEVER_USED:
        assert not re.search(rf"\b{re.escape(never)}\b", said, re.IGNORECASE), never


# ---------- gate 4: the admin count ----------


NOW = datetime(2024, 1, 5, 6, 0, tzinfo=UTC)  # Fri 05 Jan 2024, 11:30 am India


def test_admin_counts_the_week_traders_notes_and_notes_that_met_a_trade(client, engine):
    send(client)
    _notes(engine)
    with make_session(engine) as sess:
        # The signed-in test trader is a development account, which /admin leaves out: made a
        # real one here, as a trader's own sign-up is.
        sess.execute(update(m.Trader).values(development_data=False))
        sess.commit()

    def week() -> dict:
        with make_session(engine) as sess:
            view = admin_view.build(sess, running_version="x", production=False, now=NOW)
        return view["before_a_trade"]

    # /admin reads no trade: until his Rules card has paired a note, none is counted as met.
    assert week()[0]["notes"] == 5 and week()[0]["met"] == 0
    client.get("/rules")
    client.get("/rules")  # a second look stores nothing more
    with make_session(engine) as sess:
        stored = sess.scalars(select(m.AdherenceEvent.detail)).all()
    assert len(stored) == 3
    weeks = week()
    # The week of Mon 01 Jan 2024 holds all five notes, one trader, three met (worked above).
    assert weeks[0] == {
        "week": "01 Jan 2024",
        "traders": 1,
        "traders_noun": "trader",
        "notes": 5,
        "notes_noun": "notes",
        "met": 3,
    }
    # Eight weeks, newest first; the weeks before hold nothing.
    assert [w["week"] for w in weeks] == [
        "01 Jan 2024",
        "25 Dec 2023",
        "18 Dec 2023",
        "11 Dec 2023",
        "04 Dec 2023",
        "27 Nov 2023",
        "20 Nov 2023",
        "13 Nov 2023",
    ]
    assert all(w["notes"] == 0 and w["traders"] == 0 for w in weeks[1:])


def test_admin_page_says_the_count_and_names_no_trader(monkeypatch):
    app = admin_page_app(monkeypatch)
    engine = app.state.engine
    now = datetime.now(UTC)
    today = (now + IST).date().isoformat()
    clock = (now + IST - timedelta(minutes=5)).strftime("%H:%M")
    if clock > (now + IST).strftime("%H:%M"):  # five minutes back crossed midnight
        clock = "00:00"
    admin = admin_client(app, engine)  # first: it copies its record into the empty database
    planted = add_trader(engine, "planted", name="Priya Planted")
    other = add_trader(engine, "second", name="Ravi Second")
    dev = add_trader(engine, "devone", dev=True, name="Dev Account")
    _notes(
        engine,
        notes=((today, clock, "Other", "News"), (today, clock, "Other", "Other")),
        trader_id=planted,
    )
    _notes(engine, notes=((today, clock, "Other", "News"),), trader_id=other)
    _notes(engine, notes=((today, clock, "Other", "News"),), trader_id=dev)
    page = admin.get("/admin").text
    section = re.search(r'<section[^>]*data-admin="before-a-trade".*?</section>', page, re.DOTALL)
    assert section, "no Before a trade count on /admin"
    said = words(section.group(0))
    # Two real traders, three notes; no file, so none met a trade; the development account
    # counts for nothing.
    assert "Before a trade: 2 traders, 3 notes, 0 met a trade" in said
    for name in ("Priya Planted", "Ravi Second", "Dev Account", "planted", "second", "devone"):
        assert name not in said
    assert "/admin/traders/" not in section.group(0)
