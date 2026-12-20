"""TICKET-1242: the dial on home by group, each wedge its hero screen's aha, and "Start here".

Gate (the ticket) and the founder's rulings of 20 Dec 2026 (comment 18828):
- the wedges are Behaviour, Decisions, Wins and losses and Clock (home standard B4), each one
  tap from its hero screen; the centre opens Basics;
- each wedge's figure is its hero screen's aha (heroes.pick_aha), the object that screen renders;
  Wins and losses is the patterns answer until its own screen is on main;
- exactly 0 or 1 wedge is marked (B4); a group with too few trades shows its name, no figure,
  "Not enough trades yet", and is never marked;
- "Start here" under the dial: the marked group, else the first in B4 order with enough trades;
  its two sides with figures, the same side on an earlier reading where there is one, and one
  button; the same card on the signed-in "/";
- the sample's home links its hero screens, at /sample/hero/<key>.

The record is the contract fixture (tests/fixtures/mirror_contract/main.json, made up): 40
same-day WIDGETOIL option trades. Counted by hand from the JSON, before any run:

    made money (net > 0): t01 t07 t16 t27 t31 t35, together +5,000, an average winner of
    833.33. Lost: 32 trades, -30,000, an average loser of 937.50. t11 and t13 closed at 0 and
    the rate leaves them out, so 6 of 38 = 15.8, written 16 of 100. Break-even at those
    averages is 937.50 / (833.33 + 937.50) = 52.9, written 53 of 100. 16 is under it: B2's
    strike-rate test holds and Wins and losses is marked.
    By the hour opened: 10:00 is 21 trades, -13,250 (t02 t06 t07 t12 t13 t16 t17 t18 t23 t24
    t25 t26 t28 t29 t30 t32 t33 t34 t38 t39 t40: -14,750 lost, +1,500 made); 09:00 is 14
    trades, -6,850. The clock screen's aha is that pair (test_hero_clock.py's own hand count),
    its lower side 10:00, -13,250: a loss, so Clock would be marked were Wins and losses not
    marked first.
    Behaviour and Decisions: no block with enough trades on both sides (test_hero_behaviour.py,
    test_hero_after_loss.py hand counts), so both show "Not enough trades yet".

Read again without t02 (10:00, -400): 10:00 is 20 trades, -12,850; on the earlier reading it
was -13,250. 09:00 is unchanged, so the aha is still 10:00 against 09:00.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from html import unescape

from fastapi.testclient import TestClient
from sqlalchemy import select

from services.production.api import heroes as H
from services.production.api import scope_facts as SF
from services.production.api import scope_map as SM
from services.production.api.app import create_app
from services.production.db import models as m
from services.production.db.session import make_session

try:
    from services.production.api import home_groups as _HG
except ImportError:  # RED: the dial by group is not built yet
    _HG = None

D = Decimal
GROUP_NAMES = ["Behaviour", "Decisions", "Wins and losses", "Clock"]


def hg():
    assert _HG is not None, "services/production/api/home_groups.py is not built"
    return _HG


def text(html: str) -> str:
    said = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()
    return re.sub(r" ([,.:;)])", r"\1", said).replace("( ", "(")


def dials(html: str) -> list[str]:
    """The phone dial and the desktop dial, each as its SVG."""
    return re.findall(r'<svg class="scope__svg".*?</svg>', html, re.S)


def slices(svg: str) -> dict[str, str]:
    """Each wedge's <a> element, by its name (its aria-label, "Clock.")."""
    out = {}
    for a in re.findall(r'<a class="scope__slice.*?</a>', svg, re.S):
        out[re.search(r'aria-label="([^".]*)\.', a).group(1)] = a
    return out


def href(a: str) -> str:
    got = re.search(r'href="([^"]*)"', a.split(">", 1)[0])
    return got.group(1) if got else ""


def section(html: str, marker: str) -> str:
    at = html.index(marker)
    start = html.rindex("<", 0, at)
    tag = re.match(r"<(\w+)", html[start:]).group(1)
    depth, i = 0, start
    for mt in re.finditer(rf"<(/?){tag}\b[^>]*>", html[start:]):
        depth += -1 if mt.group(1) else 1
        if depth == 0:
            i = start + mt.end()
            break
    return html[start:i]


def read_again(engine, mark: str, left_out: set[str]) -> None:
    """A second reading of the same made-up record, as a new import, without `left_out`."""
    with make_session(engine) as sess:
        first = sess.scalars(select(m.Import)).one()
        raw = sess.get(m.RawFile, first.raw_file_id)
        cols = lambda row: {  # noqa: E731
            c.name: getattr(row, c.name) for c in row.__table__.columns if c.name != "id"
        }
        new_raw = m.RawFile(**{**cols(raw), "sha256": mark * 64})
        sess.add(new_raw)
        sess.flush()
        again = m.Import(
            **{**cols(first), "raw_file_id": new_raw.id, "created_at": datetime.now(UTC)}
        )
        sess.add(again)
        sess.flush()
        for t in sess.scalars(select(m.Trip).where(m.Trip.import_id == first.id)).all():
            if t.trip_id not in left_out:
                sess.add(m.Trip(**{**cols(t), "import_id": again.id}))
        sess.commit()


# ---------- gate 1 and 3: four groups, one tap each, the centre opens Basics ----------


def test_the_wedges_are_the_four_groups_in_b4_order_each_opening_its_page(client):
    for svg in dials(client.get("/mirror").text):
        wedges = slices(svg)
        assert list(wedges) == GROUP_NAMES
        assert href(wedges["Behaviour"]) == "/scope/hero/behaviour"
        assert href(wedges["Decisions"]) == "/scope/hero/after-loss"
        assert href(wedges["Clock"]) == "/scope/hero/clock"
        # Wins and losses: the page the screen map names until its hero screen is on main.
        assert href(wedges["Wins and losses"]) == "/mirror/fact/math"


def test_the_centre_opens_basics(client):
    for svg in dials(client.get("/mirror").text):
        centre = re.search(r'<a class="scope__centre-link" href="([^"]+)"', svg)
        assert centre and centre.group(1) == "/mirror/chapter/1"


def test_hovering_a_wedge_says_what_he_will_see(client):
    wedge = slices(dials(client.get("/mirror").text)[0])["Clock"]
    title = text(re.search(r"<title>(.*?)</title>", wedge).group(1))
    assert title.startswith("Scope into your clock: ")
    assert "Your first 30 minutes" in title and "Held overnight" in title


def test_no_chapter_names_on_the_home_dial(client):
    for svg in dials(client.get("/mirror").text):
        for c in SM.CHAPTERS:
            assert f'aria-label="{c.name}.' not in svg
        assert "four chapters of your story" not in svg


# ---------- gate 4: the figures and the mark, on the hand count ----------


def test_each_figure_is_the_hand_counted_one(client):
    desktop = slices(dials(client.get("/mirror").text)[1])
    assert "−₹13,250" in text(desktop["Clock"])  # 10:00, the clock aha's lower side
    assert "16 of 100" in text(desktop["Wins and losses"])  # 6 of 38 made money
    for name in ("Behaviour", "Decisions"):
        assert "scope__slice--not-enough" in desktop[name]
        assert "₹" not in text(desktop[name])


def test_exactly_one_wedge_is_marked_and_it_is_wins_and_losses(client):
    html = client.get("/mirror").text
    for svg in dials(html):
        assert svg.count('class="scope__marked"') == 1
    marked = re.findall(
        r'class="home-groups__row home-groups__row--marked" data-group="(\w[\w-]*)"', html
    )
    assert marked == ["math"]


def test_the_list_under_the_dial_says_each_wedges_words(client):
    html = client.get("/mirror").text
    rows = {
        k: text(v)
        for k, v in re.findall(
            r'<li class="home-groups__row[^"]*" data-group="([\w-]+)">(.*?)</li>', html, re.S
        )
    }
    assert list(rows) == ["behaviour", "after-loss", "math", "clock"]
    assert rows["behaviour"] == "Behaviour Not enough trades yet."
    assert rows["after-loss"] == "Decisions Not enough trades yet."
    assert "−₹13,250 across 21 trades" in rows["clock"]
    assert "16 of 100" in rows["math"]


# ---------- gate 5: every figure equals the page it opens ----------


def test_the_clock_figure_is_what_its_hero_screen_prints(client):
    wedge = slices(dials(client.get("/mirror").text)[1])["Clock"]
    aha = text(section(client.get(href(wedge)).text, 'data-hero-part="aha"'))
    assert "−₹13,250 across 21 trades" in aha


def test_the_wins_and_losses_figure_is_what_its_page_prints(client):
    wedge = slices(dials(client.get("/mirror").text)[1])["Wins and losses"]
    assert "16 of 100" in text(client.get(href(wedge)).text)


# ---------- the rule, on hand-made screens ----------


def side(label: str, net: str, enough: bool = True) -> H.Side:
    return H.Side(label, D(net), 10, f"/x/{label}", enough)


def screen(key: str, *sides: H.Side) -> H.Screen:
    block = H.Block(key="b", title="A block", partial="", sides=sides or None)
    return H.Screen(SM.HERO[key], [block], [], H.pick_aha([block]))


def items(*screens: H.Screen, patterns: dict | None = None) -> list[dict]:
    hero = {s.hero.key: s for s in screens}
    out = []
    for g in hg().GROUPS:
        if g.hero:
            out.append(hg().hero_item(g, hero[g.hero]))
        else:
            out.append(hg()._patterns_group(g, patterns or {"state": "not-enough"}))
    return SF.mark_first(out)


def test_the_wedge_shows_the_ahas_lower_side_the_object_its_screen_renders():
    s = screen("clock", side("a", "-100"), side("b", "-900"))
    got = hg().hero_item(hg().GROUPS[3], s)
    assert got["low"] is s.aha.sides[1]
    assert got["figure"] == "−₹900" and got["worse"]


def test_only_the_first_marked_group_in_b4_order_keeps_its_mark():
    got = items(
        screen("behaviour", side("a", "-50"), side("b", "200")),
        screen("after-loss", side("a", "-10"), side("b", "-300")),
        screen("clock", side("a", "-700"), side("b", "100")),
    )
    assert [i["marked"] for i in got] == [True, False, False, False]
    assert hg().start_here(got)["key"] == "behaviour"


def test_a_group_whose_lower_side_made_money_is_not_marked():
    got = items(
        screen("behaviour", side("a", "50"), side("b", "200")),
        screen("after-loss", side("a", "10"), side("b", "300")),
        screen("clock", side("a", "700"), side("b", "100")),
    )
    assert sum(i["marked"] for i in got) == 0
    # No mark: the first group in B4 order with enough trades.
    assert hg().start_here(got)["key"] == "behaviour"


def test_too_few_shows_no_figure_and_is_never_marked():
    got = items(
        screen("behaviour", side("a", "-50", enough=False), side("b", "-200")),
        screen("after-loss"),
        screen("clock", side("a", "700"), side("b", "100")),
    )
    assert [i["state"] for i in got] == ["not-enough", "not-enough", "not-enough", ""]
    assert [i["figure"] for i in got[:3]] == ["—", "—", "—"]
    assert not any(i["marked"] for i in got)
    assert hg().start_here(got)["key"] == "clock"


def test_with_nothing_enough_there_is_no_card():
    got = items(screen("behaviour"), screen("after-loss"), screen("clock"))
    assert hg().start_here(got) is None


# ---------- Start here ----------


def test_start_here_sits_under_the_dial_and_opens_the_marked_group(client):
    html = client.get("/mirror").text
    stage = section(html, 'class="stage stage--home')
    card = section(stage, "data-start-here=")
    assert stage.index("scope__svg") < stage.index("data-start-here=")
    assert 'data-start-here="math"' in card
    said = text(card)
    assert said.startswith("Start here 16 of 100")
    assert "16 of 100" in said  # the patterns answer, both sides: its rate and break-even's
    assert "Break-even at your average winner and loser: 53 of 100" in said
    assert 'href="/mirror/fact/math"' in card


def test_the_four_chapters_stay_below_the_card(client):
    html = client.get("/mirror").text
    assert html.index("data-start-here=") < html.index("Four chapters")


def test_the_first_screen_is_the_dial_and_the_card(client):
    """Ruling 2: the first screen at 390 px stays within 40 words. The stage holds the dial and
    the card only; the way into the report sits with the four chapters (ruling 5)."""
    html = client.get("/mirror").text
    stage = section(html, 'class="stage stage--home')
    assert ">Continue: " not in stage
    assert html.index(">Continue: ") < html.index("Four chapters")
    words = text(section(stage, "data-start-here=")).split()
    assert len(words) <= 30, words


def test_the_card_names_the_same_side_on_the_earlier_reading(client, engine, monkeypatch):
    # Without Wins and losses, Clock is the first marked group (its 10:00 side is a loss).
    monkeypatch.setattr(hg(), "GROUPS", tuple(g for g in hg().GROUPS if g.hero))
    read_again(engine, "c", {"t02"})
    card = text(section(client.get("/mirror").text, "data-start-here="))
    assert card.startswith("Start here WIDGETOIL options · 10:00")
    assert "−₹12,850 across 20 trades" in card
    assert "−₹6,850 across 14 trades" in card
    assert card.endswith(
        "WIDGETOIL options · 10:00 on your earlier reading: −₹13,250. Scope into your clock"
    )


def test_one_reading_says_nothing_of_an_earlier_one(client, monkeypatch):
    monkeypatch.setattr(hg(), "GROUPS", tuple(g for g in hg().GROUPS if g.hero))
    assert "earlier reading" not in client.get("/mirror").text


# ---------- the signed-in "/" ----------


def test_the_signed_in_home_carries_the_same_card(client):
    home = section(client.get("/").text, "data-start-here=")
    scope = section(client.get("/mirror").text, "data-start-here=")
    assert text(home) == text(scope)
    body = client.get("/").text
    assert 'class="scope-card' not in body
    assert '<a class="link" href="/mirror">Open your report ›</a>' in body
    assert "report-filter" not in body  # "/" draws no report filter bar


# ---------- the sample ----------


def visitor() -> TestClient:
    return TestClient(create_app())


def test_the_samples_home_links_its_hero_screens(engine):
    html = visitor().get("/sample").text
    for key in ("behaviour", "after-loss", "clock"):
        assert f'href="/sample/hero/{key}"' in html
    assert 'href="/scope/hero' not in html and 'href="/mirror' not in html


def test_a_sample_hero_screen_opens_on_the_sample_file(engine):
    v = visitor()
    for hero in SM.HEROES:
        response = v.get(f"/sample/hero/{hero.key}", follow_redirects=False)
        assert response.status_code == 200, hero.key
        page = response.text
        assert hero.screen_title in page
        assert 'href="/mirror' not in page and 'href="/scope/hero' not in page
        assert 'method="post"' not in page.lower()
        assert "on your earlier reading" not in page
    assert v.get("/sample/hero/nothing", follow_redirects=False).status_code == 404


def test_the_samples_chapters_link_their_hero_screens(engine):
    assert 'href="/sample/hero/clock"' in visitor().get("/sample/chapter/2").text
