"""TICKET-1002: on a phone a chapter's dial keeps the wedges it has on main; a fact added after it
sits in a list directly under the dial. On desktop every fact keeps its wedge.

The kit sized a wedge's contents for the facts it had: a fourth wedge in chapter 1 or 2, or a
third in chapter 3, runs past its edge at 390 px. So each fact says once whether it sits on the
phone dial (``scope_map.Fact.on_phone_dial``), and a list under the dial carries the others in
the desktop wedge's own words: its figure and noun, what the figure is of, and a link to the
fact page. Every dial main draws today is drawn byte for byte: the hashes below were taken on
main before this change.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from html import unescape
from pathlib import Path

import pytest

from services.production.api import dial as D
from services.production.api import glossary as GL
from services.production.api import scope_facts as SF
from services.production.api import scope_geometry as G
from services.production.api import scope_map as S
from tests.helpers.hub_answers import CTX
from tests.helpers.scope_chapters import IMP
from tests.unit.api import figure_pages as P

PAGES = (
    "/mirror",
    "/mirror/chapter/1",
    "/mirror/chapter/2",
    "/mirror/chapter/3",
    "/mirror/chapter/4",
)
FIT_ON_A_PHONE = 0  # the layout's own limit, as test_dial_states_facts holds every dial to it
FIT_ON_A_DESKTOP = -13  # the desktop dial as it was


@pytest.fixture()
def pages():
    """Every page with a dial, on the demo upload, as a visitor reads it."""
    from fastapi.testclient import TestClient

    from services.production.api.app import create_app

    app = create_app()
    client = TestClient(app)
    P._sign_up(client, app.state.engine, "visitor")
    P._consent(client)
    client.post(
        "/upload/demo", data={"csrf_token": P._token(client, "/upload")}, follow_redirects=False
    )
    return {path: client.get(path).text for path in PAGES}


def dials(html: str) -> list[str]:
    return re.findall(r'<div class="scope[^"]*">.*?</svg>', html, flags=re.DOTALL)


# Every dial on the demo pages, phone then desktop, as main drew them before TICKET-1002, then
# re-taken when the reading ring replaced the bezel's ticks on every page (TICKET-1037). The
# views with no reading (CHAPTERS_ON_MAIN below) are unchanged.
ON_MAIN = {
    # The reading line counts pages: one more page (TICKET-899), so "of 18" is "of 19" on Home.
    "/mirror": [
        # TICKET-1224: Home's reading line counts the pages the rail counts, 20: "of 19" is "of 20".
        # TICKET-1242: Home's dial is by group (home_groups), its figures and mark pinned by hand
        # in tests/unit/mirror/test_heroes_on_home.py; the chapter dials below are unchanged.
        # TICKET-1242 follow-up: the centre opens Where your money went and Wins and losses its
        # own hero screen (links, hover titles, and that wedge's figure is the screen's aha).
        # Changed by hand, phone and desktop: the Clock wedge's hover title names its last page
        # "Held past the day", not "Held overnight" (one held set); nothing else.
        # Changed by hand, phone and desktop (Scope's first page as one story, 26 Dec 2026): a
        # wedge with two sides prints its lower side's figure a trade, "a trade" under it, so
        # only the centre prints a whole result; test_scope_first_page_story pins it.
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "7a1fa66984c8e90c04c432bcac1138eebabd614b0be7aba69b5ef57ce1cb387d",
        # Changed by hand: the Clock wedge prints its hour as the trades list it opens totals it
        # (each trade's printed figure added up), not the exact sum cut once.
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "b336b61df7f64ce6aa1aae5ab0072968de7611ba892b4d938e6c24be68ec679c",
    ],
    # Changed by hand, both: the worst days' wedge says the five days' sum as the five day
    # figures printed under it add up (each trade's printed figure added up), not the exact sum
    # cut once; the other days are what is left of the whole period beside it.
    "/mirror/chapter/1": [
        # The other days on chapter 1's worst-days wedge count same-day trades only, since the best-and-worst-days fix.
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "9d85074596e01658358fc3dc1f86bd1c9888585f4486e07ad9464c5cefcfba56",  # phone: 1027 shortens a five-digit best trade
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "713203b95b32bfeb2ae2b235124c366660125490724bced9b2d22d9e4e509001",
    ],
    # Chapter 2 reads one more page (TICKET-899): the phone dial's line says "of 5", the desktop
    # dial gains a wedge for The minute before you bought (1001 added the one before it), and the
    # clock's long costliest-hour words break at 16 characters so they clear the narrower slice.
    # Changed by hand: chapter 2 reads two more pages, How long you held and Your strikes and
    # expiries ("of 7"), and the desktop dial gains their wedges.
    "/mirror/chapter/2": [
        # Changed by hand, both: the clock's costliest hour prints the total of the trades it opens.
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "95c7c3e05f53d3c286a371f18a2d05e5472f1ef0a7a196df24ceb01c73579c60",
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "52b281c49b524adb147ea6ef2ab9b3ad394e3023c4e9fe6cff0067afe4db126d",
    ],
    "/mirror/chapter/3": [
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "d839ba4634342b5e7f80f6770d12496e2fe52f860885c5956bec4367ac7fcd66",
        # Desktop: three more wedges since What you do next (1006), and a sixth for After
        # you closed; the phone dial is main's.
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
        "650f08d86e7c4b40da9eadb8c4b194d145ef966b55f1bceca73847b060317c65",  # TICKET-1214: After you closed's words
    ],
    "/mirror/chapter/4": [
        "159ca3ccb811dc84ab6e50a517d6ddc43277622f20d0ce5dca65e96e71fc65d9",
        "bcfed94c9cbbff5e1e5bd9d928a4d26731055ae99423a8ca1348d72550cbb572",
    ],
}
# TICKET-1214: the two desktop pins below changed only in the words "not worked out yet" and a class on
# the unworked wedges; put "not enough trades yet" back and the old digests come out.
CHAPTERS_ON_MAIN = {
    (1, "phone"): "6a3de0a598f2d9704254ac1496900547c2606c3f08cff24f7c77fb87681c401f",
    (1, "desktop"): "8bc0e2a40901ff932580ae6f52cd294b004020d7b289bb34f368379b0d69f941",
    (2, "phone"): "6907a01fd0d283f9381f7e8a9eeab1f9116e013651f2f46a083e771f89bbc948",
    (
        2,
        "desktop",
    ): "f709d3ec4b45ce4cfbc165428c159390675518b9f9334ccef16a0b3cab48df2a",  # 1001's, 899's, held's, strikes' wedges
    # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
    (3, "phone"): "4d1db9c1fa743816755c629a866787f7235de2534348eb876d39055f2101abca",
    (
        3,
        "desktop",
        # Changed by hand: only rupee figures move, rounded once half away from zero (diffed).
    ): "a209aff278f42819c9805e909000ba2e1a460964e52a61eedafb43abd7d997d7",  # six wedges (After you closed); back in one per prior (B1 parity); "after a loss, too few (needs 30)" (D9)
    (4, "phone"): "4b04bb18e7f1fa665e722a00f079c8dd4f5c1a0a83b40822b2b7cd622316fae3",
    (4, "desktop"): "255024f97536e6f44aaa175af79421bc03af6c9ebede556ba6159e68704a4196",
}

# The facts allowed on a phone dial: those main has. A fact added later must decide: join this
# list on purpose, or set on_phone_dial=False and sit in the list under the dial.
ON_THE_PHONE_DIAL = {
    "hidden",
    "worst-days",
    "money",
    "math",
    "run",
    "clock",
    "down",
    "busiest",
    "unread",
    "risk",
    "not-told",
}
OFF_THE_PHONE_DIAL = {
    "charges",  # Where the money went (995)
    "best-days",  # Your best trading days, beside the worst: added after the phone dial was sized
    "size",  # Your size after a loss (996)
    "back-in",
    "same-way",
    "next-day",  # What you do next (1006)
    "after-close",  # After you closed: added after the phone dial was sized
    "after",  # After you clicked (1001), in chapter 2's list
    "before",
    "held",  # How long you held: rows and a table, in chapter 2's list
    "strikes",  # Your strikes and expiries: two tables, in chapter 2's list
}  # The minute before you bought (899), in chapter 2's list


def sha(text) -> str:
    return hashlib.sha256(str(text).encode()).hexdigest()


def slices(svg: str) -> list[str]:
    return re.findall(r'<a class="scope__slice.*?</a>', svg, flags=re.DOTALL)


# A fact added after the dial (made up for the test): chapter 2 with a fourth fact, off the phone dial.
LATER = S.Fact("down", "After two straight losses", "down", on_phone_dial=False)


@pytest.fixture()
def later(monkeypatch):
    two = S.CHAPTERS[1]
    on_dial = tuple(
        f for f in two.facts if f.on_phone_dial
    )  # main's chapter 2, then one later fact
    chapters = (S.CHAPTERS[0], dataclasses.replace(two, facts=(*on_dial, LATER)), *S.CHAPTERS[2:])
    monkeypatch.setattr(S, "CHAPTERS", chapters)
    return SF.chapter_view(2, SF.facts(CTX, IMP))


# ---------- decided once, per fact ----------


def test_every_fact_says_whether_it_sits_on_the_phone_dial():
    assert {f.key for c in S.CHAPTERS for f in c.facts if f.on_phone_dial} == ON_THE_PHONE_DIAL
    # every fact on main stays on it; the facts added since sit in the list under the dial
    assert {f.key for c in S.CHAPTERS for f in c.facts if not f.on_phone_dial} == OFF_THE_PHONE_DIAL


# ---------- nothing else moves ----------


def test_every_dial_on_the_pages_is_drawn_as_on_main(pages):
    for path, html in pages.items():
        assert [sha(s) for s in dials(html)] == ON_MAIN[path], path


def test_every_chapter_dial_is_drawn_as_on_main():
    figs = SF.facts(CTX, IMP)
    for (n, size), digest in CHAPTERS_ON_MAIN.items():
        assert sha(D.scope_dial(SF.chapter_view(n, figs), size)) == digest, (n, size)


def test_a_chapter_with_every_fact_on_its_dial_has_no_list(pages):
    for path, html in pages.items():
        off = any(
            not f.on_phone_dial
            for c in S.CHAPTERS
            for f in c.facts
            if path in (f"/mirror/chapter/{c.number}",)
        )
        assert ("scope__list" in html) == off, path


# ---------- a fact off the phone dial ----------


def test_the_phone_dial_leaves_it_out_and_the_desktop_dial_keeps_it(later):
    phone, desk = str(D.scope_dial(later, "phone")), str(D.scope_dial(later, "desktop"))
    assert len(slices(phone)) == 3 and len(slices(desk)) == 4
    assert 'aria-label="After two straight losses.' not in phone
    assert 'aria-label="After two straight losses.' in desk
    assert sha(phone) == CHAPTERS_ON_MAIN[(2, "phone")]  # the phone dial is today's, byte for byte


def test_the_desktop_keeps_chapter_order_and_clears(later):
    assert [i["name"] for i in later["desktop_items"]] == [f.title for f in S.chapter(2).facts]
    z = G.SIZES["desktop"]
    rr = G.dial_radii("desktop", False)
    items = D.fitted(
        later["desktop_items"], z["figSizesChapter"], "desktop"
    )  # as the dial draws it
    sec = G.sectors(len(items), False)
    lay = G.layout_contents(items, sec, rr, z["figSizesChapter"])
    for i, b in enumerate(lay["blocks"]):
        assert (
            G.block_clearance(sec["slices"][i], sec["span"], lay["radius"][i], b, rr)
            >= FIT_ON_A_DESKTOP
        )


def test_the_phone_dial_still_clears(later):
    z = G.SIZES["phone"]
    rr = G.dial_radii("phone", False)
    items = [
        {
            **i,
            "figure": D.phone_rupees(i.get("phone_figure", i["figure"])),  # as the phone draws them
            "label": D.phone_rupees(i.get("phone_label", i.get("label", ""))),
        }
        for i in later["items"]
    ]
    assert len(items) == 3
    items = D.fitted(
        items, z["figSizesChapter"]
    )  # each mini as wide as its wedge clears (TICKET-1036)
    sec = G.sectors(len(items), False)
    lay = G.layout_contents(items, sec, rr, z["figSizesChapter"])
    for i, b in enumerate(lay["blocks"]):
        assert (
            G.block_clearance(sec["slices"][i], sec["span"], lay["radius"][i], b, rr)
            >= FIT_ON_A_PHONE
        )


def test_the_list_row_says_what_the_desktop_wedge_says_and_opens_the_fact(later):
    [row] = later["phone_list"]
    [wedge] = [i for i in later["desktop_items"] if i["name"] == LATER.title]
    assert row["title"] == LATER.title and row["href"] == S.fact_href("down")
    assert str(row["said"]) == wedge["figure"]
    assert row["of"] == wedge["label"].replace("\n", " ")
    assert row["finding"] is SF.facts(CTX, IMP)["down"]["finding"]


@pytest.fixture()
def client_env():
    """The app's own template environment: its filters, its Figure, its dial."""
    from services.production.api.app import TEMPLATES

    return TEMPLATES.env


def test_the_list_sits_inside_the_phone_dial_and_holds_to_880s_rule(later, client_env):
    html = client_env.from_string(
        '{% from "_components.html" import dials %}{{ dials(view) }}'
    ).render(view=later)
    phone, desktop = html.split('<div class="scope scope--desktop">', 1)
    assert "scope__list" in phone and "scope__list" not in desktop
    rows = re.findall(r'<li class="scope__list-row".*?</li>', phone, flags=re.DOTALL)
    assert len(rows) == 1
    row = rows[0]
    assert f'href="{S.fact_href("down")}"' in row and "<script" not in html
    assert 'data-known="AT_CLICK"' in row and 'data-rung="SEEN"' in row
    said = " ".join(unescape(re.sub(r"<[^>]+>", " ", row)).replace("\xa0", " ").split())
    words = said.removeprefix(LATER.title).split()
    assert len(words) >= 3, said
    assert set(re.findall(r"[a-z]+", " ".join(words).lower())) & GL.nouns(), said


def test_a_fact_with_too_few_trades_says_so_in_the_list(later, client_env):
    rows = [{**later["phone_list"][0], "state": "not-enough"}]
    html = client_env.from_string(
        '{% from "_components.html" import dial %}{{ dial(view) }}'
    ).render(view={**later, "phone_list": rows})
    assert "Not enough trades yet." in html


def test_a_row_is_a_tap_target_of_44_px():
    css = Path("services/production/api/static/css/app.css").read_text(encoding="utf-8")
    rule = re.search(r"\.scope__list-row a[^{]*\{([^}]*)\}", css)
    assert rule and "min-height: 44px" in rule.group(1)
