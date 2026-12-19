"""TICKET-1341: the door is Scope's product page (rikk's ruling of 19 Dec 2026, replacing the
one-screen door of 1254). Signed out, "/" opens with the line, the sentence, "Use my tradebook"
and "See a demo", then the three promises; beside them the sample report's dial, and below its
opening sentence, the four chapters, the proof, the brokers, the promises and a closing band.
Every figure on it is the sample report's own. Words: D9 request 18759, signed in 18760.
The question of 914 stays gone (Pawan's ruling of 18 Dec: "Remove it"); old links
(/?said=..., /#door-form) still land on it.

Also 1257's gate: "Use my tradebook" opens /signup, a screen of its own with the login id, the
password and "Create account", one line on what comes next and the two field hints, and nothing
else. Its errors draw the same screen with one error line; the sign-up cap still answers 429.
From "Create account" he is on the consent page, and from "Agree and continue" on the upload
page ("Short login, consent as is", 18 Dec).

The sentence is pinned here as typed in the PR for Pawan's signature (gate line 4), not read
back from door.py, so a change to it turns this red until the signed text is put here.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from services.production.accounts import consent as cs
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.no_claims import NEVER_USED
from tests.helpers.read_again import words
from tests.helpers.upload import CSRF

SENTENCE = (
    "Scope reads your broker's trade file and shows where your results came from, trade by trade."
)
HEADLINE = "See what your tradebook has been hiding."
TRUST = "Read-only. We never ask for your broker password. No buy or sell calls."
CONNECT = ["Zerodha", "Dhan", "Upstox", "Groww", "Fyers"]
BY_FILE = ["Angel One", "Kotak Securities", "Any other Indian broker"]
ADDS = [
    "Where your P&amp;L came from ›",
    "Your patterns ›",
    "After a loss ›",
    "Your process",
    "Your Journal",
    "Every rupee, traceable",
]
FOUND = "What Scope found in an invented trader's file"
LINES = (
    "Brokers: Dhan, Groww, Zerodha and Fyers.",
    # Changed by hand for TICKET-1320: "password" is exact; a connection takes a key, not it.
    "We never ask for your broker password.",
    "No buy or sell calls. Free today.",
    "No third party receives your file. Delete everything whenever you want.",
)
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
    return page.split('<header class="stage stage--door on-navy', 1)[1].split("</header>", 1)[0]


def pitch(page: str) -> str:
    return stage(page).split('<div class="door__pitch">', 1)[1].split("<figure", 1)[0]


def outside_the_sample(page: str) -> str:
    """The door's words with the sample's dial and findings taken out, and the questions: those
    are /questions' answers, product facts (a file limit, a backup window), not trading figures."""
    page = re.sub(r'<figure class="door__sample">.*?</figure>', "", page, flags=re.DOTALL)
    start = page.index('<section class="door__section door__found"')
    page = page[:start] + page[page.index('aria-labelledby="door-why"') :]
    start = page.index('aria-labelledby="door-questions"')
    page = page[:start] + page[page.index("door__closing") :]
    return page.split('<footer class="site-footer">', 1)[0]  # the company's line and its years


def main(page: str) -> str:
    return page.split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1]


# ---------- Gate 1: the line, the sentence, two buttons and the promises, first ----------


def test_the_door_opens_with_the_line_the_sentence_two_buttons_and_the_promises(engine):
    page = visitor().get("/").text
    top = pitch(page)
    h1 = re.findall(r'<h1 class="title door__title">(.*?)</h1>', top)
    assert [words(h) for h in h1] == [HEADLINE]
    assert re.findall(r'<a class="btn[^"]*"[^>]*>[^<]*</a>', top) == [USE, DEMO]
    order = [top.index(x) for x in ("door__title", "door__lead", USE, DEMO, "door__trust")]
    assert order == sorted(order)
    assert words(top) == f"{HEADLINE} {SENTENCE} Use my tradebook See a demo {TRUST}"


def test_on_a_phone_nothing_comes_before_the_buttons_but_the_line_and_the_sentence(engine):
    """At 390 x 844 the band is one column, so the first screen is what comes first in it: the
    pitch, before the sample (read at 390 and 360 in the browser on 19 Dec)."""
    top = stage(visitor().get("/").text)
    assert top.index("door__pitch") < top.index("door__sample")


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


# ---------- Gate 2: the sample report's own dial and sentence ----------


def test_the_band_carries_the_sample_reports_dial_labelled_as_invented(engine):
    top = stage(visitor().get("/").text)
    sample = top.split('<figure class="door__sample">', 1)[1].split("</figure>", 1)[0]
    assert (
        words(
            re.search(r'<figcaption class="label door__sample-tag">(.*?)</figcaption>', sample)[1]
        )
        == "Sample"
    )
    assert 'class="scope' in sample  # the dial itself
    assert "Open the sample report" not in visitor().get("/").text  # See a demo already goes there
    assert 'href="/mirror' not in sample  # its links stay inside the sample


def card(door: str, name: str) -> tuple[str, str]:
    """A finding card's big figure and its line, as words."""
    cards = re.findall(r'<li class="door__finding">(.*?)</li>', door, re.DOTALL)
    for c in cards:
        if words(c).startswith(name):
            big = re.search(
                r'<span class="door__finding-figure">(.*?)</span>\s*<span', c, re.DOTALL
            )
            line = re.search(
                r'<span class="body-small door__finding-line">(.*?)</span>\s*<a', c, re.DOTALL
            )
            return words(big[1]), words(line[1])
    raise AssertionError(f"no card {name!r}: {[words(c)[:40] for c in cards]}")


def test_four_findings_each_one_figure_one_line_and_its_trades(engine):
    """Read against the sample report's own pages, not against the code that draws them."""
    client = visitor()
    door = main(client.get("/").text)
    assert FOUND in words(door)
    assert door.count('<li class="door__finding">') == 4
    names = re.findall(r'<span class="label door__finding-name">(.*?)</span>', door)
    assert names == [
        "How fast you went back in",
        "Your worst trading days",
        "Your wins and losses",
        "Longest losing run",
    ]
    for href in re.findall(r'<a class="link door__finding-open" href="([^"]+)">', door):
        assert href.startswith("/sample/fact/"), href
        assert client.get(href).status_code == 200, href
    assert 'href="/mirror' not in door
    assert "lots" not in words(door)  # an average of lots is not how a trader counts

    chapter_3 = words(client.get("/sample/chapter/3").text)
    big, line = card(door, "How fast you went back in")
    after_win = re.search(r"After a win or a flat trade (\d+ minutes?)", chapter_3)[1]
    assert f"After a loss {big}" in chapter_3 and line.endswith(f"After a win: {after_win}.")

    home = words(client.get("/sample").text)
    big, line = card(door, "Your worst trading days")
    days = re.search(r"of (\d+) trading days", line)[1]
    assert f"of your {days} trading days carried {big} of your losses" in home

    big, line = card(door, "Your wins and losses")
    even = re.search(r"Break-even needed (\d+ of 100)", line)[1]
    assert f"{big} same-day trades made money" in home
    assert f"Break-even at your average winner and loser: {even}" in home

    big, _line = card(door, "Longest losing run")
    assert big in words(client.get("/sample/chapter/2").text)


def test_the_door_opens_the_samples_own_sentence(engine):
    """Read against /sample itself, the page that sentence belongs to, not against the code."""
    client = visitor()
    door = client.get("/").text
    verdict = door.split('<p class="heading door__verdict-line">', 1)[1].split("</p>", 1)[0]
    sample = client.get("/sample").text
    said = sample.split('<h1 class="title fact__title">', 1)[1].split("</h1>", 1)[0]
    assert words(verdict) == words(said)
    assert re.search(r"\d", words(verdict))  # a sentence with its figures, not an empty one


def test_every_figure_on_the_door_is_the_sample_reports_own(engine):
    """914 gate 4: the only figures are the sample's dial and findings. Outside them, the only
    digits are the step numbers."""
    rest = outside_the_sample(body(visitor().get("/").text))
    assert not re.search(r"\d", words(rest)), words(rest)


def test_the_door_shows_without_the_sample_when_it_cannot_be_drawn(engine, monkeypatch):
    from services.production.api import routes_sample

    def cannot(_request):
        raise RuntimeError("the sample cannot be read")

    monkeypatch.setattr(routes_sample, "_PREVIEW", {}, raising=False)
    monkeypatch.setattr(routes_sample, "sample_trader_id", cannot)
    page = visitor().get("/")
    assert page.status_code == 200
    assert HEADLINE in words(page.text) and USE in page.text and DEMO in page.text
    assert "door__sample" not in page.text and "door__found" not in page.text


# ---------- Gate 3: the chapters, the proof, the brokers, the promises, one more way in ----------


def test_the_story_runs_findings_why_bring_in_questions_then_the_closing_band(engine):
    under = main(visitor().get("/").text)
    marks = (
        'id="door-found"',
        'id="door-why"',
        'id="door-bring"',
        'id="door-questions"',
        "door__closing",
    )
    order = [under.index(x) for x in marks]
    assert order == sorted(order)
    adds = re.findall(r'class="door__add-title[^"]*"[^>]*>(.*?)</(?:a|span)>', under)
    assert adds == ADDS
    for href in re.findall(r'<a class="door__add-title link" href="([^"]+)">', under):
        assert href.startswith("/sample/chapter/"), href
    closing = under.split('class="door__section door__closing on-navy">', 1)[1].split("</section>")[
        0
    ]
    assert "Start with your own file." in words(closing) and USE in closing and DEMO in closing
    footer = under.split('<footer class="site-footer">', 1)[1].split("</footer>", 1)[0]
    assert "© PlusEV 2020-2026. All Rights Reserved." in words(footer)
    for label, href in (("Products", "/products"), ("Contact us", "/contact")):
        assert f'href="https://plusev.in{href}">{label}</a>' in footer
    assert 'target="_blank" rel="noopener noreferrer" aria-label="LinkedIn"' in footer
    assert "Built by PlusEV" not in under


def test_connect_with_auto_sync_or_drop_the_file_from_any_broker(engine):
    """rikk's ruling of 19 Dec (TICKET-1341, comment 18772): the connect card is said as working."""
    under = main(visitor().get("/").text)
    ways = re.findall(r'<div class="door__way">(.*?)</div>', under, re.DOTALL)
    connect, by_file = (words(w) for w in ways)
    assert connect.startswith("Auto-sync Connect your broker Connect once. Every trading session's")
    assert connect.endswith(" ".join(CONNECT))
    assert by_file.startswith(
        "Any broker Or drop its file Download your trade file and drop it in."
    )
    assert by_file.endswith(" ".join(BY_FILE))
    assert "Sahi" not in words(under)  # its file is a P&L statement, not a list of trades


def test_the_questions_are_questions_own_answers_and_link_to_all(engine):
    """Read against /questions itself (TICKET-1308), not against the door's code."""
    client = visitor()
    door = main(client.get("/").text)
    asked = re.findall(r'<summary class="door__question-asked">(.*?)</summary>', door)
    said = [
        words(a)
        for a in re.findall(
            r'<p class="body-small door__question-answer">(.*?)</p>', door, re.DOTALL
        )
    ]
    page = words(client.get("/questions").text)
    assert len(asked) == 6 and "Which brokers can I bring?" not in [words(a) for a in asked]
    for question, answer in zip(asked, said, strict=True):
        assert f"{words(question)} {answer}" in page, question
    assert '<a class="link" href="/questions">All questions ›</a>' in door


def test_no_link_to_a_page_the_website_does_not_have(engine):
    page = visitor().get("/").text
    assert "plusev.in/scope" not in page and "More about Scope" not in page


# ---------- Gate 4: no promise about results ----------


def test_the_door_carries_no_promise(engine):
    """No better/best/first, nothing about returns, no never-used word, anywhere on the door."""
    text = words(body(visitor().get("/").text))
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


def test_the_door_sign_in_and_sign_up_each_carry_both_ways_in(engine):
    """rikk, 19 Dec 2026: Sign in and Sign up both on the bar of all three signed-out pages."""
    for path, here in (("/", None), ("/login", "/login"), ("/signup", "/signup")):
        bar = visitor().get(path).text.split('<div class="stage__bar">', 1)[1].split("</div>", 1)[0]
        assert 'href="/login"' in bar and ">Sign in</a>" in bar, path
        assert 'class="door__sign-up" href="/signup"' in bar and ">Sign up</a>" in bar, path
        if here:
            assert f'href="{here}" aria-current="page"' in bar, path
    assert '<a class="link" href="/signup">Create an account' in visitor().get("/login").text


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
    assert cs.CURRENT.version == "1" and cs.CURRENT.reviewed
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
    # Changed by hand for 1341: "Create an account" opens the sign-up form, not the door.
    assert 'href="/signup">Create an account' in page
