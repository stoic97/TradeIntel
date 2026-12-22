"""TICKET-1244: the hero screen "What you did after a loss", one tap from chapter 3 under
"Scope into your decisions".

It fills 1246's frame (/scope/hero/<key>, scope/hero/frame.html). The founder's rulings of 17 Dec
2026 on 1246 (comment 18355) stand in for the unbuilt catalogue and ledger: ruling 4 says each
block reads the computation its live fact page already runs (back-in, size, same-way, down) at
the level the existing gate returns; an item with no existing computation is left out. The
visual rulings (comment 18359): a story strip of one of his days first, then for each decision a
"k of n" meter in ink, the gate's chip and a signed split bar.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades, 1 to 10 Sep 2026, every one bought. Counted by hand from the
JSON, before the code was written.

How fast you went back in (B1: a day's next trade after the last one to close, the first such
entry only; an exit at the very minute of an entry has not closed before it):
    after a loss: t03; t05 t06 t07 t09; t11 t13; t15 t16 t18; t20-t26; t29 t30; t33 t34 t35;
                  t38 t39 t40 = 1+4+2+3+7+2+3+3 = 25 trades,
                  -400 -5,000 +0 -500 -11,000 -1,000 -500 -750 = -19,150
    after a win or a flat trade: t12 (after t11, level) -100, t28 -1,000, t32 -500, t36 -1,000
                  = 4 trades, -2,600
    So "25 of 29 next trades came right after a loss"; under 30 in each group: not enough.
Your size after a loss and Same way again (every trade with a closed trade before it, the first
entry or not, so t08 and t17 join; a level trade before it puts t12 in neither group):
    after a loss: the 25 above, t08 -2,000 and t17 -1,000 = 27 trades, -22,150
    after a win: t28, t32, t36 = 3 trades, -2,500
    Size: 27 of 30 came right after a loss. Same way: every trade is a bought option, so after a
    loss none went the other way: 0 of 27.
After two straight losses (B2, the card's own table): 24 trades opened once two had closed; 17
came right after two losses in a row, -15,500; the other 7, -4,500. So 17 of 24.
No block has enough trades on both sides, so the aha is the first decision block: back in.
The day with the most trades right after a loss: 7 Sep 2026, t20 to t26 (7); t19 to t26, every
one a loss, each opened five minutes after the one before closed.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html import unescape

import pytest

from services.production.api import report_filter as RF
from services.production.api import scope_map as SM
from services.production.mirror import metrics as mx

try:
    from services.production.api import heroes as H
except ImportError:  # pragma: no cover - the frame is 1246's
    H = None

HERO = "/scope/hero/after-loss"
BOOK = "WIDGETOIL options"
BLOCK_ORDER = ["story", "back-in", "size", "same-way", "down"]
DECISIONS = BLOCK_ORDER[1:]


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:])", r"\1", said)


def section(html: str, marker: str) -> str:
    """The element that opens at `marker` (an attribute), up to its matching close tag."""
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth, i = 0, start
    for m in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            i = start + m.end()
            break
    return html[start:i]


def block(html: str, key: str) -> str:
    return section(html, f'data-hero-block="{key}"')


def meter(part: str) -> tuple[int, int]:
    m = re.search(r'<div class="hero-meter">.*?</div>', part, re.DOTALL)
    assert m, "no count meter"
    k, n = re.search(r"(\d+(?:,\d{3})*) of (\d+(?:,\d{3})*)", text(m.group(0))).groups()
    return int(k.replace(",", "")), int(n.replace(",", ""))


# ---------- declared in the frame, one tap from chapter 3 ----------


def test_the_screen_is_declared_in_heroes_for_chapter_three():
    hero = SM.HERO.get("after-loss")
    assert hero is not None, "no after-loss hero in scope_map.HEROES"
    assert hero.title == "Scope into your decisions"  # ruling 2's link words
    assert hero.chapter == 3
    assert hero.heading == "What you did after a loss"
    assert SM.hero_href("after-loss") == HERO
    assert "after-loss" in H.BUILDERS


def test_chapter_three_links_to_it_in_one_tap(client):
    html = client.get("/mirror/chapter/3").text
    link = re.search(rf'<a [^>]*href="{HERO}"[^>]*>(.*?)</a>', html, re.DOTALL)
    assert link and text(link.group(1)) == "Scope into your decisions"


@pytest.mark.parametrize("n", [1, 2, 4])
def test_no_other_chapter_carries_it(client, n):
    assert f'href="{HERO}"' not in client.get(f"/mirror/chapter/{n}").text


def test_the_frame_fills_its_parts_in_order(client):
    r = client.get(HERO)
    assert r.status_code == 200
    html = r.text
    assert re.search(r'<h1 class="title">\s*What you did after a loss\s*</h1>', html)
    marks = [
        'data-hero-part="aha"',
        *[f'data-hero-block="{k}"' for k in BLOCK_ORDER],
        'data-hero-part="remember"',
        'data-hero-part="rule"',
    ]
    assert [m for m in marks if m not in html] == []
    at = [html.index(m) for m in marks]
    assert at == sorted(at), (
        "aha, the story, the four decisions in the ticket's order, numbers, rule"
    )


def test_signed_out_it_sends_him_to_sign_in(client):
    client.cookies.clear()
    r = client.get(HERO, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


# ---------- the first block: one of his days, told ----------


def test_the_story_is_the_day_with_the_most_trades_right_after_a_loss(client):
    part = block(client.get(HERO).text, "story")
    said = text(part)
    assert "07 Sep 2026" in said  # by hand: 7 trades right after a loss, more than any other day
    assert 'href="/mirror/day/2026-09-07"' in part
    steps = re.findall(r'<li class="hero-step[^"]*".*?</li>', part, re.DOTALL)
    # By hand: t19 to t26, opened 09:20, 09:30 ... 10:30, in the order he opened them.
    assert [re.search(r"\d\d:\d\d", text(s)).group(0) for s in steps] == [
        "09:20",
        "09:30",
        "09:40",
        "09:50",
        "10:00",
        "10:10",
        "10:20",
        "10:30",
    ]
    nets = [re.search(r"[−+]?₹[\d,]+", text(s)).group(0) for s in steps]
    assert nets == ["−₹1,000", "−₹1,000"] + ["−₹2,000"] * 4 + ["−₹1,000", "−₹1,000"]
    # Each trade after the first came five minutes after the one before closed: the run page's
    # own row words (scope_map.gap_words).
    assert said.count("Back in after 5:00") == 7
    for s in steps:
        assert 'href="/mirror/day/2026-09-07"' in s  # each figure opens the day it is on


def test_the_story_lines_are_the_generators_own(client):
    """The lines under the strip are scope/_story_lines.html's, from mx.day_story, as the five
    worst days say them: on this day no switch, no size step and no re-entry within two
    minutes (every gap is five minutes), so none is said."""
    said = text(block(client.get(HERO).text, "story"))
    assert "You switched" not in said and "within 2 minutes" not in said
    assert "your size" not in said


# ---------- the four decisions: k of n, the gate's chip, the split ----------

HAND = {
    # block: (k, n), (first side label, trades, rupees), (second side label, trades, rupees)
    "back-in": (
        (25, 29),
        ("After a loss", 25, "−₹19,150"),
        ("After a win or a flat trade", 4, "−₹2,600"),
    ),
    "size": ((27, 30), ("After a loss", 27, "−₹22,150"), ("After a win", 3, "−₹2,500")),
    "same-way": ((0, 27), ("After a loss", 27, "−₹22,150"), ("After a win", 3, "−₹2,500")),
    "down": (
        (17, 24),
        ("After two straight losses", 17, "−₹15,500"),
        ("Your other trades after two had closed", 7, "−₹4,500"),
    ),
}


@pytest.mark.parametrize("key", DECISIONS)
def test_each_decision_counts_k_of_n_as_counted_by_hand(client, key):
    part = block(client.get(HERO).text, key)
    assert meter(part) == HAND[key][0]
    said = text(part)
    for label, n, rupees in HAND[key][1:]:
        assert f"{label}: {rupees} across {n} trades" in said, (key, label)
    assert 'class="hero-split"' in part


@pytest.mark.parametrize("key", DECISIONS)
def test_counts_are_ink_and_only_rupees_take_colour(client, key):
    part = block(client.get(HERO).text, key)
    m = re.search(r'<div class="hero-meter">.*?</div>', part, re.DOTALL).group(0)
    assert "num--loss" not in m and "num--gain" not in m
    assert "%" not in text(part)


def _page(client, key: str) -> str:
    return text(client.get(f"/mirror/fact/{key}").text)


def test_every_count_is_its_live_fact_pages(client):
    html = client.get(HERO).text
    back_in, size, same_way, down = (meter(block(html, k)) for k in DECISIONS)
    page = _page(client, "back-in")
    loss, other = re.search(
        r"(\d+(?:,\d{3})*) trades came next after a loss and (\d+(?:,\d{3})*) after a win or a flat trade",
        page,
    ).groups()
    assert back_in == (int(loss), int(loss) + int(other))
    page = _page(client, "size")
    loss, win = re.search(
        r"After a loss you took (\d+(?:,\d{3})*) trades, too few to average; after a win, (\d+(?:,\d{3})*)",
        page,
    ).groups()
    assert size == (int(loss), int(loss) + int(win))
    page = _page(client, "same-way")
    rows = re.search(r"After a loss (\d+(?:,\d{3})*) (\d+(?:,\d{3})*) After a win", page).groups()
    assert same_way == (int(rows[1]), int(rows[0]) + int(rows[1]))  # the other way, of after a loss
    page = _page(client, "down")
    population, condition = re.search(
        r"These are the (\d+(?:,\d{3})*) trades you opened once at least two earlier trades that day had "
        r"closed. (\d+(?:,\d{3})*) came right after two losses in a row",
        page,
    ).groups()
    assert down == (int(condition), int(population))


def test_down_rupees_are_the_cards_own(client):
    """The chapter 3 card prints each group's result; the block's two sides are those figures."""
    card = text(client.get("/mirror/chapter/3").text)
    assert "After two straight losses 17 −₹15,500" in card
    assert "Your other trades after two had closed 7 −₹4,500" in card
    said = text(block(client.get(HERO).text, "down"))
    assert "After two straight losses: −₹15,500 across 17 trades" in said
    assert "Your other trades after two had closed: −₹4,500 across 7 trades" in said


@pytest.mark.parametrize("key", ["back-in", "size", "same-way"])
def test_each_side_is_what_its_list_adds_up_to(client, key):
    """Each side opens the list its page opens for that group; the figure is that list's trades,
    as each row prints them, added up: the sum of the list's own day totals."""
    part = section(block(client.get(HERO).text, key), 'class="mirror hero-pair"')
    sides = re.findall(r'<a class="figure-link" href="([^"]+after=[^"]+)"[^>]*>([^<]+)</a>', part)
    assert sides, key
    for href, figure in sides[:2]:
        listing = text(client.get(unescape(href)).text)
        totals = re.findall(r"[\d,]+ trades? · ([−+]?₹[\d,]+)", listing)
        values = [int(t.replace("₹", "").replace(",", "").replace("−", "-")) for t in totals]
        mine = int(unescape(figure).replace("₹", "").replace(",", "").replace("−", "-"))
        assert sum(values) == mine, (key, href)


@pytest.mark.parametrize("key", DECISIONS)
def test_each_meter_opens_the_trades_it_counts(client, key):
    """n opens its list wherever one list holds exactly those trades, and that list says n."""
    part = block(client.get(HERO).text, key)
    m = re.search(r'<div class="hero-meter">.*?</div>', part, re.DOTALL).group(0)
    hrefs = re.findall(r'href="([^"]+)"', m)
    assert hrefs, key
    k, n = HAND[key][0]
    for href in hrefs:
        listing = text(client.get(unescape(href)).text)
        # The list's count line: "n trades.", or "shown of all trades." once a filter is on.
        assert re.search(rf"\b({k}|{n})( of \d+)? trades?\.", listing), (key, href)


@pytest.mark.parametrize("key", DECISIONS)
def test_the_chip_is_the_level_the_pages_gate_returns(client, key):
    """By hand every group here is under its page's minimum: not enough trades yet, and no block
    states a direction."""
    part = block(client.get(HERO).text, key)
    chip = re.search(r'<span class="hero-meter__chip">(.*?)</span>', part, re.DOTALL)
    assert chip and text(chip.group(1)) == "Not enough trades yet"


def test_a_worth_watching_level_is_said_as_the_page_says_it(client, monkeypatch):
    """B2's gate returns worth watching: the down block's chip says so, and its words are the
    page's own; nothing in it states a direction."""
    from services.shared.conditions import b2_shuffle

    real = mx.post_loss_check

    def watching(trips):
        got = real(trips)
        from dataclasses import replace

        return replace(got, level=b2_shuffle.WORTH_WATCHING)

    monkeypatch.setattr(mx, "post_loss_check", watching)
    part = block(client.get(HERO).text, "down")
    chip = re.search(r'<span class="hero-meter__chip">(.*?)</span>', part, re.DOTALL)
    assert text(chip.group(1)) == "Worth watching"
    page = _page(client, "down")
    line = "Something showed up here, but it didn't clear the bar a finding has to clear."
    assert line in page and line in text(part)


def test_a_finding_is_said_only_where_the_page_says_one(client, monkeypatch):
    """B2 a finding: the page states its direction sentence; the block's chip is a finding and
    it carries the same sentence, word for word."""
    from dataclasses import replace

    from services.shared.conditions import b2_shuffle

    real = mx.post_loss_check
    monkeypatch.setattr(
        mx, "post_loss_check", lambda trips: replace(real(trips), level=b2_shuffle.FINDING)
    )
    part = block(client.get(HERO).text, "down")
    chip = re.search(r'<span class="hero-meter__chip">(.*?)</span>', part, re.DOTALL)
    assert text(chip.group(1)) == "A finding"
    sentence = "After two straight losses, your next trades averaged"
    assert sentence in _page(client, "down") and sentence in text(part)


def test_how_it_was_checked_sits_behind_the_info_disclosure(client):
    html = client.get(HERO).text
    for key, words in (
        ("back-in", "A trade still open when the next one started is not the one before it."),
        ("size", "These are trades you opened once an earlier trade that day had closed"),
        ("same-way", "Each trade is paired with the last trade that closed before it"),
        ("down", "you opened once at least two earlier trades that day had closed"),
    ):
        part = block(html, key)
        how = re.search(r'<details class="hero-how">(.*?)</details>', part, re.DOTALL)
        assert how, key
        assert "How it was checked" in text(how.group(1))
        assert words in text(how.group(1)), key
        assert words in _page(client, key), key  # the page's own words, not new ones


def test_the_down_count_reads_in_one_pass_and_n_is_explained_behind_the_info(client):
    """rikk's D9 sign-off on PR #397: the meter says "k of n times, you traded again right after
    two losses in a row."; what n counts sits behind "How it was checked"."""
    part = block(client.get(HERO).text, "down")
    meter_words = text(re.search(r'<div class="hero-meter">.*?</div>', part, re.DOTALL).group(0))
    assert "17 of 24 times, you traded again right after two losses in a row." in meter_words
    assert "opened once two had closed" not in meter_words
    how = text(re.search(r'<details class="hero-how">(.*?)</details>', part, re.DOTALL).group(1))
    assert (
        "Each time counted here is a trade you opened once at least two earlier trades that day "
        "had closed." in how
    )


def test_every_chart_has_its_figures_as_a_folded_table(client):
    html = client.get(HERO).text
    for key in DECISIONS:
        part = block(html, key)
        folded = re.search(r'<details class="hero-numbers">(.*?)</details>', part, re.DOTALL)
        assert folded and "As numbers" in folded.group(1) and "<table" in folded.group(1), key


def test_under_a_book_filter_the_counts_are_still_the_pages(client):
    r = client.get(
        "/mirror/filter",
        params={"period": "all", "book": BOOK, "next": HERO},
        follow_redirects=False,
    )
    assert r.headers["location"] == HERO
    assert RF.COOKIE in client.cookies
    test_every_count_is_its_live_fact_pages(client)


# ---------- the aha, numbers to remember, the rule place ----------


def test_with_no_block_having_enough_the_aha_is_the_first_decision(client):
    part = section(client.get(HERO).text, 'data-hero-part="aha"')
    assert 'href="#hero-back-in"' in part
    said = text(part)
    # Per trade (1369), by hand: 19,150 / 25 = 766; 2,600 / 4 = 650. After a loss is worse per
    # trade too, so it still leads.
    assert "After a loss: −₹19,150 across 25 trades, −₹766 a trade (too few trades)." in said
    assert "After a win or a flat trade: −₹2,600 across 4 trades, −₹650 a trade" in said
    assert said.index("After a loss:") < said.index("After a win or a flat trade:")
    assert 'class="hero-split"' in part


def test_the_aha_never_falls_on_the_story():
    side = H.Side(label="x", net=Decimal("-5"), trades=1, href=None, enough=False)
    blocks = [
        H.Block(key="story", title="s", partial="", in_aha=False),
        H.Block(key="a", title="a", partial="", sides=(side, side)),
    ]
    assert H.pick_aha(blocks).key == "a"


def test_numbers_to_remember_are_two_or_three_and_each_opens_its_trades(client):
    part = section(client.get(HERO).text, 'data-hero-part="remember"')
    items = re.findall(r"<li\b.*?</li>", part, re.DOTALL)
    assert 2 <= len(items) <= 3
    for item in items:
        assert re.search(r'href="/mirror/fact/[a-z-]+/trades', item), item
    said = text(part)
    # By hand: back in after a loss -19,150 over 25; after two losses 17 of 24; the other way
    # after a loss 0 of 27.
    assert "−₹19,150" in said
    assert "17 of 24" in said and "0 of 27" in said
    # rikk's D9 words (PR #397): the down count read in one pass, in both places.
    assert "17 of 24 times, you traded again right after two losses in a row" in said
    assert "opened once two had closed" not in said
    assert "was" not in said.split()  # one reading: nothing to say it was


def test_a_later_reading_says_what_each_number_was(client, engine):
    """A second reading without t40 (10 Sep, -250, right after a loss and after two losses in a
    row): back in after a loss is -19,150 + 250 = -18,900 over 24; after two losses, 16 of 23;
    the other way after a loss, 0 of 26. Each says what it was."""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from services.production.db import models as m
    from services.production.db.session import make_session

    with make_session(engine) as sess:
        first = sess.scalars(select(m.Import)).one()
        raw = sess.get(m.RawFile, first.raw_file_id)
        cols = lambda row: {  # noqa: E731
            c.name: getattr(row, c.name) for c in row.__table__.columns if c.name != "id"
        }
        new_raw = m.RawFile(**{**cols(raw), "sha256": "d" * 64})
        sess.add(new_raw)
        sess.flush()
        again = m.Import(
            **{**cols(first), "raw_file_id": new_raw.id, "created_at": datetime.now(UTC)}
        )
        sess.add(again)
        sess.flush()
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == first.id)).all():
            if t.trip_id != "t40":
                sess.add(m.Trip(**{**cols(t), "import_id": again.id}))
        sess.commit()
    said = text(section(client.get(HERO).text, 'data-hero-part="remember"'))
    assert re.search(r"18,900\s*was\s*−₹19,150", said), said
    assert re.search(r"16 of 23\s*was\s*17 of 24", said), said
    assert re.search(r"0 of 26\s*was\s*0 of 27", said), said


def test_the_rule_place_names_the_ahas_part(client):
    part = section(client.get(HERO).text, 'data-hero-part="rule"')
    assert "After a loss" in text(part)
    assert "Set this as my rule" in part and "<form" not in part


def test_every_link_on_the_screen_opens(client):
    html = client.get(HERO).text
    body = html[html.index('data-hero-part="aha"') :]
    hrefs = {
        unescape(h)
        for h in re.findall(r'href="([^"#]+)"', body)
        if h.startswith(("/mirror", "/scope"))
    }
    assert hrefs
    for href in sorted(hrefs):
        assert client.get(href).status_code == 200, href


# ---------- what the screen never says ----------


def test_it_never_names_a_feeling_a_cause_a_cost_or_a_grade(client):
    said = text(client.get(HERO).text).lower()
    for words in (
        r"\brevenge\b",
        r"\btilt",
        r"\bfear",
        r"\bdisciplin",
        r"\bimpuls",
        r"\bemotion",
        r"\bshould\b",
        r"\bwould have\b",
        r"\bcost you\b",
        r"\bsaved?\b",
        r"\bstopp(ed|ing)\b",
        r"\bgood\b",
        r"\bbad\b",
        r"\bmistake",
    ):
        assert re.search(words, said) is None, words


def test_back_in_within_two_minutes_is_not_counted_across_his_history(client):
    """metrics.RE_ENTRY_SECONDS: two minutes is a count on one day in one book; across days it is
    pre-registered research and no page says it. Only the story's own day may say it."""
    html = client.get(HERO).text
    rest = html.replace(block(html, "story"), "")
    assert "within 2 minutes" not in text(rest)
    assert "within two minutes" not in text(rest)


def test_a_long_row_label_wraps_rather_than_widen_the_phone_page():
    # Staging check of 18 Dec 2026: "Your other trades after two had closed" held its table
    # 16 px past a 390 px screen. Hero tables wrap their text cells; figures stay on one line.
    from pathlib import Path

    css = Path("services/production/api/static/css/pages/hero.css").read_text()
    rule = re.search(r"\.hero-numbers \.table td:not\(\.table__num\) \{([^}]*)\}", css)
    assert rule and "white-space: normal" in rule.group(1)
