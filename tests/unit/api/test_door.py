"""TICKET-1254: the door on one screen. Signed out, "/" says what Scope is in one sentence and
offers two buttons, "Use my tradebook" and "See a demo". The question, its four answers and
"You said" are gone (Pawan's ruling of 18 Dec: "Remove it"). Under the buttons, at most four
short lines and one link to plusev.in/scope; 60 words in all; the brokers line names Dhan and
Groww. Old links (/?said=..., /#door-form) still land on it.

Also 1257's gate: "Use my tradebook" opens /signup, a screen of its own with the login id, the
password and "Create account", one line on what comes next and the two field hints, and nothing
else. Its errors draw the same screen with one error line; the sign-up cap still answers 429.
From "Create account" he is on the consent page, and from "Agree and continue" on the upload
page ("Short login, consent as is", 18 Dec).

The sentence is pinned here as typed in the PR for Pawan's signature (gate line 4), not read
back from door.py, so a change to it turns this red until the signed text is put here.
"""

from __future__ import annotations

import dataclasses
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from services.production.accounts import consent as cs
from services.production.api import brokers, door
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.no_claims import NEVER_USED
from tests.helpers.read_again import words
from tests.helpers.upload import CSRF

SENTENCE = (
    "Scope reads your broker's trade file and shows where your results came from, trade by trade."
)
LINES = (
    # Changed by hand for TICKET-1374: the door names Connect's six cards, in Connect's order.
    "Brokers: Zerodha, Dhan, Upstox, Groww, Angel One and Fyers.",
    # Changed by hand for TICKET-1320: "password" is exact; a connection takes a key, not it.
    "We never ask for your broker password.",
    "No buy or sell calls. Free today.",
    # Changed by hand for TICKET-1415: the sentence on backups, signed on TICKET-1105 (17941).
    "No third party receives your file. Delete everything whenever you want. Your record goes from "
    "Scope straight away; backup copies are erased within 29 days.",
)
BACKUPS = "Your record goes from Scope straight away; backup copies are erased within 29 days."
MORE = '<a class="link" href="https://plusev.in/scope">More about Scope</a>'
USE = '<a class="btn btn--on-navy btn--block" href="/signup">Use my tradebook</a>'
DEMO = '<a class="btn btn--text-on-navy btn--block door__demo" href="/sample">See a demo</a>'

# What the door said before (TICKET-914), none of which is said now.
GONE = (
    "When your first trade of the day loses, what usually happens next?",
    "I make it back",
    "I break even",
    "I lose more",
    "I don't know",
    "You said",
    "You give us",
    "Dhan today",
    "See a sample report",
)

FORM = 'action="/signup"'
PASSWORD = "a-long-enough-password"
NEXT = "Next: a page on what we keep and why, then your file."
LOGIN_HINT = "Any name you like."
PASSWORD_HINT = (
    "At least 12 characters. We don't ask for your email or phone, so we can't call or message "
    "you. It also means no reset link, so keep this password safe."
)
# The consent text as it stands on main before this change (accounts/consent.py, version "1"):
# the first words of what is stored, typed here so a reword of the page turns this red.
CONSENT_OPENS = "The file you upload, exactly as your broker produced it."


def visitor() -> TestClient:
    return TestClient(create_app())


def body(page: str) -> str:
    return page.split("<body>", 1)[1].split("</body>", 1)[0]


def stage(page: str) -> str:
    return page.split('<header class="stage stage--door on-navy">', 1)[1].split("</header>", 1)[0]


def main(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1]


# ---------- Gate 1: one sentence and two buttons ----------


def test_the_door_is_one_sentence_and_two_buttons(engine):
    page = visitor().get("/").text
    top = stage(page)
    h1 = re.findall(r'<h1 class="title door__title">(.*?)</h1>', top)
    assert [words(h) for h in h1] == [SENTENCE]
    assert re.findall(r'<a class="btn[^"]*"[^>]*>[^<]*</a>', top) == [USE, DEMO]
    assert top.index("door__title") < top.index(USE) < top.index(DEMO)


def test_the_question_its_answers_and_what_he_said_are_gone(engine):
    for path in ("/", "/?said=make-back", "/?said=unknown"):
        text = words(visitor().get(path).text)
        for old in GONE:
            assert old not in text, (path, old)
    assert "said=" not in visitor().get("/").text


def test_the_door_has_no_form(engine):
    page = visitor().get("/").text
    assert FORM not in page and "<form" not in page


# ---------- Gate 2: each button is one tap ----------


def test_use_my_tradebook_opens_the_sign_up_screen_in_one_tap(engine):
    client = visitor()
    page = client.get("/signup")
    assert page.status_code == 200 and FORM in page.text


def test_see_a_demo_opens_the_sample_report_in_one_tap(engine):
    client = visitor()
    page = client.get("/sample")
    assert page.status_code == 200 and str(page.url).endswith("/sample")
    assert "Sample trader, invented." in words(page.text)


# ---------- Gate 3: four short lines, one link, 60 words ----------


# Changed by hand for TICKET-1307: the door now ends with the one public line, "{N} tradebooks
# read so far" (D9-signed on that ticket, comments 18620 and 18621). These three tests run with
# a count, so the door's rules are checked as a visitor on a site with uploads sees it.
COUNT_LINE = "173 tradebooks read so far"


@pytest.fixture()
def _a_count(monkeypatch):
    from services.production.api import public_count

    public_count.forget()
    monkeypatch.setattr(public_count, "tradebooks_read", lambda sess: 173)
    yield
    public_count.forget()


def _without_count(html: str) -> str:
    return re.sub(r'<p class="[^"]*public-count[^"]*"[^>]*>.*?</p>', "", html, flags=re.DOTALL)


def test_under_the_buttons_four_short_lines_and_one_link_to_plusev_scope(engine, _a_count):
    page = visitor().get("/").text
    under = main(page)
    lines = re.findall(r"<li[^>]*>(.*?)</li>", under, re.DOTALL)
    assert [words(li) for li in lines] == list(LINES)
    assert len(lines) <= 4
    assert words(under) == " ".join(LINES) + " More about Scope " + COUNT_LINE
    assert under.count("<a ") == 1 and MORE in under


def test_the_brokers_line_names_every_broker_scope_reads(engine):
    text = words(visitor().get("/").text)
    assert "Brokers: Zerodha, Dhan, Upstox, Groww, Angel One and Fyers." in text


def _without_backups(text: str) -> str:
    """The door's words without the sentence on backups. Changed by hand for TICKET-1415: Pawan
    signed it for the door (TICKET-1105, comment 17941) and no other line may change to make
    room, so the 60-word cap and the no-figure rule read the rest of the door. It is left out
    once, whole and as signed: any other word or figure is still counted."""
    assert text.count(BACKUPS) == 1, text
    return " ".join(text.replace(BACKUPS, "").split())


def _counted(page: str) -> list[str]:
    """The door's words as the 60-word cap counts them. Changed by hand for TICKET-1374 (rikk's
    ruling, comment 18957): the broker names on the broker line (each name of brokers.CARDS, the
    list Connect draws, as many words as the name has: "Angel One" is two) are counted outside
    the cap, so a broker added on Connect never forces another line to be rewritten. Left out:
    each name word, with the comma or full stop written onto it. Counted: every other word on
    the door, the line's "Brokers:" and the "and" before its last name included."""
    said = _without_backups(words(body(_without_count(page)))).split()
    line = door.broker_line().split()
    at = next(i for i in range(len(said)) if said[i : i + len(line)] == line)
    names = [w for b in brokers.CARDS for w in b.name.split()]
    named = [w for w in line if w.rstrip(",.") in names]
    assert [w.rstrip(",.") for w in named] == names, (named, names)
    kept = [w for w in line if w not in named]
    assert kept == ["Brokers:", "and"], kept
    return said[:at] + kept + said[at + len(line) :]


def test_the_whole_door_is_sixty_words_or_fewer(engine, _a_count):
    """The door's own words stay within 60, the broker names and the signed sentence on backups
    apart (``_counted``). The count of tradebooks read (TICKET-1307) is measured apart: rikk
    asked for it on the landing page, and it is one line of five words."""
    page = visitor().get("/").text
    said = _counted(page)
    assert len(said) <= 60, (len(said), " ".join(said))
    counted = re.findall(r'<p class="[^"]*public-count[^"]*"[^>]*>(.*?)</p>', page, re.DOTALL)
    assert len(counted) == 1 and len(words(counted[0]).split()) == 5


def test_a_seventh_card_on_connect_leaves_the_counted_words_unchanged(
    engine, _a_count, monkeypatch
):
    """TICKET-1374 (rikk, 18957): a made-up seventh card on Connect joins the broker line, and
    the words the cap counts stay the same, word for word."""
    before = _counted(visitor().get("/").text)
    seventh = dataclasses.replace(brokers.CARDS[0], key="madeup", name="Madeup Broking")
    monkeypatch.setattr(brokers, "CARDS", (*brokers.CARDS, seventh))
    # The door builds its lines when the app starts; this is that start with seven cards.
    monkeypatch.setattr(door, "LINES", (door.broker_line(), *door.LINES[1:]))
    page = visitor().get("/").text
    assert "and Madeup Broking." in words(page)
    assert _counted(page) == before


def test_the_door_carries_no_figure_and_no_promise(engine, _a_count):
    """No figure that is not the sample report's own (914 gate 4): the door has none but the
    count of tradebooks read (TICKET-1307), checked to be that line alone. And no
    better/best/first, nothing about returns, no never-used word."""
    page = visitor().get("/").text
    counted = re.findall(r'<p class="[^"]*public-count[^"]*"[^>]*>(.*?)</p>', page, re.DOTALL)
    assert [words(c) for c in counted] == [COUNT_LINE]
    text = _without_backups(words(body(_without_count(page))))
    assert not re.search(r"\d", text), text
    for word in ("better", "best", "first", "return", "profit", "guarantee"):
        assert not re.search(rf"(?i)\b{word}", text), word
    for word in NEVER_USED:
        assert not re.search(rf"(?i)\b{re.escape(word)}\b", text), word


# ---------- Gate 5: old links land, the mark and Sign in stay ----------


def test_old_links_still_land_on_the_door(engine):
    door = visitor().get("/").text
    for path in ("/?said=make-back", "/?said=anything-at-all", "/?said=", "/#door-form"):
        page = visitor().get(path)
        assert page.status_code == 200, path
        assert page.text == door or SENTENCE in words(page.text), path
        assert USE in page.text and DEMO in page.text, path


def test_the_mark_links_to_plusev_and_sign_in_is_on_the_bar(engine):
    top = stage(visitor().get("/").text)
    bar = top.split('<div class="stage__bar">', 1)[1].split("</div>", 1)[0]
    assert bar.startswith('<a href="https://plusev.in" aria-label="PlusEV">')
    assert '<a class="link link--on-navy door__sign-in" href="/login">Sign in</a>' in bar


# ---------- 1257, gate 1 and 2: the sign-up screen of its own ----------


def test_sign_up_is_a_screen_of_its_own_with_two_fields_and_one_button(engine):
    page = visitor().get("/signup").text
    form = re.search(r'<form[^>]*action="/signup"[^>]*>(.*?)</form>', page, re.DOTALL)[1]
    names = set(re.findall(r'name="([^"]+)"', form)) - {"csrf_token"}
    assert names == {"login_id", "password"}
    assert '<button class="btn btn--primary btn--block" type="submit">Create account</button>' in (
        form
    )
    assert SENTENCE not in words(page) and "Use my tradebook" not in page
    assert "See a demo" not in page


def test_sign_up_says_what_comes_next_and_the_two_hints_and_nothing_else(engine):
    text = words(main(visitor().get("/signup").text))
    assert text == (
        f"Create your account Choose a login id {LOGIN_HINT} Password {PASSWORD_HINT} "
        f"Create account {NEXT}"
    )


def test_sign_up_asks_no_question_and_no_email_phone_or_name(engine):
    page = visitor().get("/signup").text
    text = words(body(page))
    assert "?" not in text
    for name in ("email", "phone", "display_name", "name="):
        assert f'name="{name}"' not in page and f'type="{name}"' not in page
    assert 'minlength="12"' in page


def test_sign_up_keeps_the_mark_and_sign_in(engine):
    page = visitor().get("/signup").text
    assert 'href="https://plusev.in"' in page and 'href="/login"' in page


# ---------- 1257, gate 4: errors redraw this screen; the cap still answers 429 ----------


def sign_up(client: TestClient, login_id: str, password: str = PASSWORD):
    csrf = CSRF.search(client.get("/signup").text).group(1)
    return client.post(
        "/signup",
        data={"login_id": login_id, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )


def assert_the_sign_up_screen_with(page, error: str) -> None:
    assert page.status_code == 400, page.status_code
    assert FORM in page.text and SENTENCE not in words(page.text)
    alerts = re.findall(
        r'<p class="field__error field__error--block" role="alert">(.*?)</p>', page.text
    )
    assert alerts == [error], alerts
    assert words(main(page.text)).startswith(f"Create your account {error} Choose a login id")


def test_a_short_password_redraws_the_sign_up_screen_with_one_line(engine):
    page = sign_up(visitor(), "newcomer", "short")
    error = re.search(r'role="alert">(.*?)</p>', page.text)[1]
    assert "12" in error
    assert_the_sign_up_screen_with(page, error)


def test_a_missing_login_id_redraws_the_sign_up_screen_with_one_line(engine):
    assert_the_sign_up_screen_with(sign_up(visitor(), "   "), "A login id is needed.")


def test_a_taken_login_id_redraws_the_sign_up_screen_with_one_line(engine):
    assert sign_up(visitor(), "taken").status_code == 303
    assert_the_sign_up_screen_with(sign_up(visitor(), "taken"), "That login id is taken.")


def test_the_cap_still_answers_429_with_its_wait_on_the_sign_up_screen(engine, monkeypatch):
    app = create_app()
    client = TestClient(app)
    monkeypatch.setattr(app.state.signups, "wait_seconds", lambda _connection: 600)
    page = sign_up(client, "one-too-many")
    assert page.status_code == 429 and page.headers["Retry-After"] == "600"
    assert FORM in page.text and SENTENCE not in words(page.text)
    assert "Try again in 10 minutes." in words(page.text)
    with make_session(engine) as sess:
        assert sess.scalar(select(func.count()).select_from(m.Trader)) == 0


# ---------- 1257, gate 3: two taps from the form to choosing his file ----------


def test_create_account_then_agree_and_continue_is_the_upload_page(engine):
    client = visitor()
    consent = client.post(
        "/signup",
        data={
            "login_id": "newcomer",
            "password": PASSWORD,
            "csrf_token": CSRF.search(client.get("/signup").text).group(1),
        },
    )
    assert consent.url.path == "/consent", consent.url
    assert "Agree and continue" in consent.text
    upload = client.post(
        "/consent",
        data={"diagnosis": "yes", "csrf_token": CSRF.search(consent.text).group(1)},
    )
    assert upload.url.path == "/connect", upload.url  # step 1 asks which broker (1270)
    assert "Which broker do you trade with?" in upload.text


# ---------- 1257, gate 5: the consent page is as it was ----------


def test_the_consent_text_and_its_version_are_unchanged(engine):
    # Version 2 (22 Dec 2026) adds Google sign-in and the recovery email; its opening is version 1's.
    assert cs.CURRENT.version == "2" and cs.CURRENT.reviewed
    assert cs.CURRENT.what_we_store.startswith(CONSENT_OPENS)
    client = visitor()
    sign_up(client, "newcomer")
    assert CONSENT_OPENS in words(client.get("/consent").text)


def test_signing_up_needs_only_a_login_id_and_a_password(engine):
    assert sign_up(visitor(), "newcomer").status_code == 303
    with make_session(engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == "newcomer")).one()
    assert trader.display_name == "newcomer"


def test_sign_in_carries_the_logo_and_a_way_to_reach_us(engine):
    page = visitor().get("/login").text
    assert 'class="lockup' in page
    assert (
        "Forgot your password? Your account has no email, so a reset goes through us: "
        "team@plusev.in"
    ) in words(page)
    assert 'href="mailto:team@plusev.in"' in page
    assert 'href="/"' in page
