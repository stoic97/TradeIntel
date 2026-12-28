"""The screens where a trader sets his own rules by tapping, and the page that counts them.

His rules, our counting, never our suggestion: no text box, nothing chosen in advance,
nothing ranked or praised, and a rule is never edited once set.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import func, select

from services.production.api import formatting
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.rules import adherence as A
from services.production.rules import chips
from tests.conftest import TEST_FILE_KEY
from tests.helpers.read_again import send
from tests.helpers.read_again import words as _words
from tests.helpers.rule_clock import set_clock
from tests.helpers.upload import CSRF

SCREENS = (
    "/rules",
    "/rules/today",
    "/rules/set",
    "/rules/set?factor=most_trades",
    "/rules/click",
    "/rules/click?book=Other",
)
NUDGES = (
    "recommend",
    "we suggest",
    "suggested",
    "best",
    "better",
    "good rule",
    "you should",
    "try ",
)
NOT_OURS = ("your rule", "your plan", "your system")  # the framework's own language rule


def words(page: str) -> str:
    """Read aloud: a tag closing just before a full stop leaves no space before it."""
    return _words(page).replace(" .", ".")


def token(client) -> str:
    return CSRF.search(client.get("/rules/today").text).group(1)


def declarations(engine) -> list[m.RuleDeclaration]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.RuleDeclaration).order_by(m.RuleDeclaration.id)))


def test_every_screen_opens_signed_in(client):
    for path in SCREENS:
        assert client.get(path).status_code == 200, path


def test_signed_out_they_ask_for_sign_in(engine):
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    for path in SCREENS:
        assert TestClient(create_app()).get(path, follow_redirects=False).status_code == 303


def test_no_screen_has_a_text_input(client):
    send(client)
    pages = [client.get(p).text for p in SCREENS]
    pages.append(
        client.post(
            "/rules/click",
            data={"book": "Other", "reason": "My setup", "csrf_token": token(client)},
        ).text
    )
    for page in pages:
        assert "<textarea" not in page
        for tag in re.findall(r"<input[^>]*>", page):
            assert 'type="hidden"' in tag, tag


def test_nothing_is_chosen_in_advance_ranked_or_praised(client):
    send(client)
    for path in SCREENS:
        page = client.get(path).text
        for mark in ("checked", "selected", 'aria-pressed="true"', "recommended", "btn--primary"):
            assert mark not in page.split("<main", 1)[1], (path, mark)
        said = words(page).lower()
        for nudge in NUDGES:
            assert nudge not in said, (path, nudge)
        # Whole words, as test_no_claims reads them: the page is "Your rules" by the founder's
        # gate (TICKET-1350 line 1), and "your rules" is his rules, never "your rule".
        for word in NOT_OURS:
            assert not re.search(rf"\b{re.escape(word)}\b", said), (path, word)


def test_the_chips_are_shown_alike_in_their_listed_order(client):
    page = client.get("/rules/today").text
    for key in chips.BEFORE_SESSION:
        f = chips.FACTORS[key]
        form = page[page.index(f'name="factor" value="{key}"') :]
        form = form[: form.index("</form>")]
        assert re.findall(r'name="value" value="(\d+)"', form) == [str(v) for v in f.values]
        assert len(set(re.findall(r'<button class="([^"]+)"', form))) == 1


def test_a_tap_sets_a_dated_rule_for_today(client, engine):
    before = datetime.now(UTC)
    r = client.post(
        "/rules/today",
        data={"factor": "most_trades", "value": "3", "csrf_token": token(client)},
        follow_redirects=False,
    )
    assert r.status_code == 303
    (rule,) = declarations(engine)
    assert (rule.factor, rule.value, rule.screen) == ("most_trades", 3, "before_session")
    assert rule.applies_from == rule.applies_to and rule.declared_at >= before
    assert rule.text == "At most 3 trades in a day"
    assert "At most 3 trades in a day" in words(client.get("/rules/today").text)


def test_a_chip_the_lists_dont_hold_is_refused(client, engine):
    for data in (
        {"factor": "most_trades", "value": "7"},
        {"factor": "most_lots", "value": "2"},
        {"factor": "nonsense", "value": "1"},
        {"factor": "most_trades", "value": "x"},
    ):
        r = client.post("/rules/today", data={**data, "csrf_token": token(client)})
        assert r.status_code == 400, data
    assert declarations(engine) == []


def test_a_rule_is_never_edited_a_newer_one_is_added(client, engine):
    for value in ("3", "5"):
        client.post(
            "/rules/today",
            data={"factor": "most_trades", "value": value, "csrf_token": token(client)},
        )
    first, second = declarations(engine)
    assert (first.value, second.value) == (3, 5) and first.declared_at <= second.declared_at
    assert issubclass(m.RuleDeclaration, m._InsertOnly)
    routes = {getattr(r, "path", "") for r in client.app.routes}
    assert not [p for p in routes if p.startswith("/rules") and ("edit" in p or "{" in p)]


def test_a_standing_rule_takes_two_taps_and_counts_from_then_on(client, engine):
    page = client.get("/rules/set").text
    assert 'href="/rules/set?factor=most_lots"' in page
    r = client.post(
        "/rules/set",
        data={"factor": "most_lots", "value": "2", "csrf_token": token(client)},
        follow_redirects=False,
    )
    assert r.status_code == 303
    (rule,) = declarations(engine)
    assert rule.applies_to is None and rule.screen == "standing"


def test_count_and_cost_come_first_and_not_enough_trades_yet_renders(client, engine):
    send(client)  # six trades, early January 2024, no charges column
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="At most 5 lots a trade",
                declared_at=datetime(2024, 1, 1, tzinfo=UTC),
                factor="most_lots",
                value=5,
                applies_from="2024-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
    said = words(client.get("/rules").text)
    assert "6 trades counted. Your file has no charges, so their cost isn't known." in said
    assert "Not enough trades yet: 6 of 30." in said
    assert said.index("6 trades counted") < said.index("Not enough trades yet")
    # no verdict on the trades before the stated number (the card's days are TICKET-1350's)
    assert not re.search(r"Kept on \d+ of \d+ trades\.", said)


def test_at_the_number_stated_at_the_start_it_says_how_often_it_was_kept(
    client, engine, monkeypatch
):
    send(client)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="At most 5 lots a trade",
                declared_at=datetime(2024, 1, 1, tzinfo=UTC),
                factor="most_lots",
                value=5,
                applies_from="2024-01-01",
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()
    monkeypatch.setattr(A, "VERDICT_AT", 6)
    said = words(client.get("/rules").text)
    assert "Kept on 6 of 6 trades." in said
    assert "Not enough trades yet" not in said


def test_before_a_trade_two_taps_store_a_note_and_show_his_own_counts(client, engine):
    send(client)
    page = client.get("/rules/click").text
    books = re.findall(r'href="/rules/click\?book=([^"]+)"', page)
    assert "Other" in books and len(books) >= 2
    r = client.post(
        "/rules/click", data={"book": "Other", "reason": "My setup", "csrf_token": token(client)}
    )
    said = words(r.text)
    assert "Noted: Other, My setup." in said
    assert "In Other your file has 6 trades" in said
    with make_session(engine) as sess:
        assert sess.scalar(select(func.count()).select_from(m.PreTradeNote)) == 1
    bad = client.post(
        "/rules/click",
        data={"book": "Other", "reason": "Because I said so", "csrf_token": token(client)},
    )
    assert bad.status_code == 400


def test_deleting_the_account_takes_his_rules_and_notes(client, engine, tmp_path):
    from services.production.accounts import deletion
    from services.production.accounts.file_store import FileStore

    client.post(
        "/rules/today", data={"factor": "most_trades", "value": "3", "csrf_token": token(client)}
    )
    client.post(
        "/rules/click", data={"book": "Other", "reason": "News", "csrf_token": token(client)}
    )
    store = FileStore(tmp_path, TEST_FILE_KEY)
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        found = deletion.nothing_remains(sess, store, trader.id)
        assert {"rule_declaration", "pre_trade_note"} <= set(found)
        deletion.delete_trader(sess, store, trader=trader)
        sess.commit()
        assert deletion.nothing_remains(sess, store, trader.id) == []


def test_home_leads_to_the_rules(client):
    send(client)
    assert 'href="/rules"' in client.get("/").text


# TICKET-1212: charges Scope calculated are known, so the page never says they aren't.
NO_CHARGES = "Your file has no charges, so their cost isn't known."
PRICED = "WIDGETOIL 17 OCT 6950 CALL"
PRICED_FILE = (
    "\n".join(
        [
            "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,Trade Price,Trade Value,Status",
            f"2024-10-01,10:00:00,{PRICED},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
            f"2024-10-01,10:30:00,{PRICED},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
            f"2024-10-02,10:00:00,{PRICED},BUY,INTRADAY,MCX,Commodity,100,52.00,5200.00,Traded",
            f"2024-10-02,10:30:00,{PRICED},SELL,INTRADAY,MCX,Commodity,100,57.00,5700.00,Traded",
        ]
    )
    + "\n"
).encode()


def _standing_lots_rule(engine, day: str) -> None:
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader)).one()
        sess.add(
            m.RuleDeclaration(
                trader_id=trader.id,
                text="At most 5 lots a trade",
                declared_at=datetime.fromisoformat(f"{day}T00:00:00+00:00"),
                factor="most_lots",
                value=5,
                applies_from=day,
                applies_to=None,
                screen="standing",
            )
        )
        sess.commit()


def test_calculated_charges_are_known_so_the_no_charges_sentence_is_not_said(client, engine):
    assert send(client, content=PRICED_FILE, name="tradebook_charges.csv").status_code in (302, 303)
    with make_session(engine) as sess:
        assert (
            sess.scalar(select(m.TripCharge.id).where(m.TripCharge.source == "calculated").limit(1))
            is not None
        )
    _standing_lots_rule(engine, "2024-09-30")
    said = words(client.get("/rules").text)
    assert "2 trades counted." in said
    assert NO_CHARGES not in said


def test_a_record_with_no_charges_at_all_still_says_so(client, engine):
    send(client)  # January 2024: before the rate table starts, and no charges column
    _standing_lots_rule(engine, "2024-01-01")
    assert NO_CHARGES in words(client.get("/rules").text)


def test_a_limit_set_again_shows_one_current_limit_and_the_earlier_one_dated(
    client, engine, monkeypatch
):
    """Your rules (TICKET-1350): today's rows hold the newer limit only (a one-day limit is never a
    standing card). Since 1396 the tab draws today when it is asked for, Before the session
    says the limit set for today, and both stay readable, each dated, under the folded Earlier
    rules at the tab's foot. The clock is a trading day before the close (TICKET-1441)."""
    set_clock(monkeypatch, "2026-12-24", "09:00")
    for value in ("1", "2"):
        client.post(
            "/rules/today",
            data={"factor": "most_trades", "value": value, "csrf_token": token(client)},
        )
    first, _second = declarations(engine)
    day = first.applies_from
    page = client.get(f"/rules?day={day}").text
    today = re.search(r'data-section="today".*?</section>', page, re.DOTALL).group(0)
    assert "At most 2 trades in a day" in words(today)
    assert "At most 1 trade in a day" not in words(today)
    before = words(client.get("/rules/today").text)
    assert "Set for today: At most 2 trades in a day." in before
    assert 'data-block="rules"' not in page  # a one-day limit is never a standing card
    earlier = words(re.search(r'data-section="earlier".*?</section>', page, re.DOTALL).group(0))
    on = formatting.day(first.applies_from)
    assert "At most 1 trade in a day For " + on in earlier
    assert "At most 2 trades in a day For " + on in earlier
