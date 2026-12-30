"""TICKET-1183: on a 349 px phone a signed rupee figure stays whole and a book's name wraps at its
spaces.

Found by Megha on a Nothing Phone (4a) at 349 px, portrait, in the train-3 retest:

- /mirror/fact/hidden: "Choosing with only what you knew then: −₹…" ended a line on the minus
  and began the next on the rupee sign. The figure was a bare link to its trades, outside the
  non-breaking figure TICKET-1114 gave the Journal (``<span class="num num--loss">``), and a
  browser may break between U+2212 and U+20B9.
- /mirror/fact/math: the per-book table broke book names mid-word ("Crud/e optio/ns"): app.css
  set ``overflow-wrap: anywhere`` on ``.math__table td.table__text``.

Pinned here, on pages rendered by the app on the made-up demo record:

1. The hiding page's two figures for previous result, at a made-up loss, are each one
   non-breaking figure: sign and amount inside one ``.num`` span.
2. On all 18 fact pages (17 at the ticket, 996's size fact since), no "−", "–" or "+" is parted from the "₹" after it by a place a line may
   break: the nearest element holding both computes ``white-space: nowrap`` under the
   stylesheets the page loads, worked out at 349 and 320 px.
3. The math page's book-name cells compute neither ``overflow-wrap: anywhere``/``break-word``
   nor ``word-break: break-all``/``break-word``, so a name wraps only at its spaces.

4. Gate 1 at a made-up loss on the page as rendered: the hiding page drawn with a made-up loss
   in its previous-result rows writes both figures as one non-breaking figure, never parted.
5. Gate 3 on a made-up record with long book names ("CRUDEOIL options", "NIFTY BANK options",
   "NIFTY MIDCAP SELECT options", "NIFTYNXT50 options"): the math page's name cells wrap at
   spaces only and every per-book table sits in its labelled scroll box; chapter 2's card, a
   link that can hold no focusable scroll box, keeps its mid-word fallback.

Whether it fits is a browser fact: measured at 349 and 320 px before and after, on the PR.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.production.api import scope_facts, scope_map
from services.production.api.app import create_app
from services.production.mirror import metrics as mx
from services.production.mirror.metrics import PreviousResult
from tests.helpers.form_token import token_for
from tests.helpers.upload import sign_up

CSS_DIR = Path("services/production/api/static/css")
SHEETS = ("components.css", "motion.css", "app.css")  # the order layout.html loads them
WIDTHS = (349, 320)
KEYS = tuple(f.key for c in scope_map.CHAPTERS for f in c.facts)
SIGNS = "−–-+"
RUPEE = "₹"
SKIP = {"script", "style", "svg", "title", "template", "head"}
VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}
INHERITED = ("white-space", "overflow-wrap", "word-break")


# --- the stylesheets, as a phone of a given width applies them --------------------------------


def _rules(width: int) -> list[tuple[str, dict[str, tuple[str, bool]], int]]:
    """(selector, {property: (value, important)}, source order) for every rule that applies at
    ``width``. A media query is read for its min-/max-width; any other condition applies."""
    out, order = [], 0
    for name in SHEETS:
        css = re.sub(
            r"/\*.*?\*/", "", (CSS_DIR / name).read_text(encoding="utf-8"), flags=re.DOTALL
        )
        stack: list[bool] = []
        i = 0
        while i < len(css):
            j = css.find("{", i)
            k = css.find("}", i)
            if k != -1 and (j == -1 or k < j):
                if stack:
                    stack.pop()
                i = k + 1
                continue
            if j == -1:
                break
            head = css[i:j].strip()
            if head.startswith("@"):
                if head.startswith(("@keyframes", "@font-face")):
                    depth, p = 1, j + 1
                    while depth:
                        depth += {"{": 1, "}": -1}.get(css[p], 0)
                        p += 1
                    i = p
                    continue
                ok = True
                for kind, px in re.findall(r"(min|max)-width:\s*(\d+)px", head):
                    ok &= width >= int(px) if kind == "min" else width <= int(px)
                stack.append(ok)
                i = j + 1
                continue
            end = css.find("}", j)
            body = css[j + 1 : end]
            i = end + 1
            if not all(stack):
                continue
            decls = {}
            for d in body.split(";"):
                if ":" in d:
                    prop, _, value = d.partition(":")
                    value = value.strip()
                    decls[prop.strip().lower()] = (
                        value.replace("!important", "").strip(),
                        "!important" in value,
                    )
            for sel in head.split(","):
                order += 1
                out.append((sel.strip(), decls, order))
    return out


class Node:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: Node | None):
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.classes = set((attrs.get("class") or "").split())
        self.children: list[Node] = []
        self.first = parent is not None and not parent.children
        if parent is not None:
            parent.children.append(self)

    def chain(self) -> list[Node]:
        out, n = [], self
        while n is not None:
            out.append(n)
            n = n.parent
        return out


COMPOUND = re.compile(r"^([a-z][\w-]*|\*)?((?:\.[\w-]+|\[[^\]]+\]|::?[\w-]+(?:\([^)]*\))?)*)$")


def _compound(node: Node, text: str) -> bool | None:
    """Whether ``node`` matches one compound selector; None when this reader can't tell."""
    m = COMPOUND.match(text)
    if not m:
        return None
    tag, rest = m.group(1), m.group(2)
    if tag and tag != "*" and tag != node.tag:
        return False
    for part in re.findall(r"\.[\w-]+|\[[^\]]+\]|::?[\w-]+(?:\([^)]*\))?", rest):
        if part.startswith("."):
            if part[1:] not in node.classes:
                return False
        elif part.startswith("["):
            name, _, value = part[1:-1].partition("=")
            have = node.attrs.get(name.strip())
            if have is None and name.strip() not in node.attrs:
                return False
            if value and have != value.strip().strip("\"'"):
                return False
        elif part == ":first-child":
            if not node.first:
                return False
        elif part == ":last-child":
            if node.parent is None or node.parent.children[-1] is not node:
                return False
        else:
            return None  # :hover, ::before, :not(...): not a rule a resting page shows
    return True


def matches(node: Node, selector: str) -> bool | None:
    if re.search(r"[>+~]", re.sub(r"\[[^\]]*\]|\([^)]*\)", "", selector)):
        return None
    parts = selector.split()
    if not parts:
        return False
    last = _compound(node, parts[-1])
    if not last:
        return last
    ancestors = node.chain()[1:]
    for part in reversed(parts[:-1]):
        while ancestors and not _compound(ancestors[0], part):
            ancestors = ancestors[1:]
        if not ancestors:
            return False
        ancestors = ancestors[1:]
    return True


def specificity(selector: str) -> tuple[int, int, int]:
    s = re.sub(r"\([^)]*\)", "", selector)
    return (
        s.count("#"),
        len(re.findall(r"\.[\w-]+|\[[^\]]+\]|(?<!:):[\w-]+", s)),
        len(re.findall(r"(?:^|\s)[a-z][\w-]*", s)),
    )


def computed(node: Node, prop: str, rules, *, unknown_applies: bool) -> str:
    """The value ``prop`` computes to on ``node``: its winning declaration, or its parent's."""
    best = None
    style = node.attrs.get("style") or ""
    m = re.search(rf"(?:^|;)\s*{prop}\s*:\s*([^;]+)", style)
    if m:
        best = ((0, 1, (1, 0, 0), 0), m.group(1).replace("!important", "").strip())
    for sel, decls, order in rules:
        if prop not in decls:
            continue
        hit = matches(node, sel)
        if hit is None:
            hit = unknown_applies
        if not hit:
            continue
        value, important = decls[prop]
        key = (int(important), 0, specificity(sel), order)
        if best is None or key > best[0]:
            best = (key, value)
    if best is not None and best[1] != "inherit":
        return best[1]
    return (
        computed(node.parent, prop, rules, unknown_applies=unknown_applies)
        if node.parent
        else "normal"
    )


# --- a page, as its text sits in its elements ---------------------------------------------------


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.at = self.root
        self.text: list[tuple[str, Node]] = []  # one entry per character a reader sees
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.at)
        if tag in VOID:
            return
        if tag in SKIP or "hidden" in node.attrs:
            self.skip += 1
            node.attrs["__skip"] = "1"
        self.at = node

    def handle_endtag(self, tag):
        n = self.at
        while n is not None and n.tag != tag:
            n = n.parent
        if n is None:
            return
        cur = self.at
        while cur is not n.parent:
            if "__skip" in cur.attrs:
                self.skip -= 1
            cur = cur.parent
        self.at = n.parent

    def handle_data(self, data):
        if not self.skip:
            self.text.extend((ch, self.at) for ch in data)


def tree(html: str) -> _Tree:
    t = _Tree()
    t.feed(html)
    t.close()
    return t


def _common(a: Node, b: Node) -> Node:
    seen = {id(n) for n in a.chain()}
    return next(n for n in b.chain() if id(n) in seen)


def parted_figures(html: str, width: int) -> list[str]:
    """Every sign followed by a rupee sign where a line may break between them, with what is
    around it: the nearest element holding both does not compute ``white-space: nowrap``."""
    rules = _rules(width)
    t = tree(html)
    bad, cache = [], {}
    for i in range(len(t.text) - 1):
        (sign, a), (rupee, b) = t.text[i], t.text[i + 1]
        if sign not in SIGNS or rupee != RUPEE:
            continue
        holder = _common(a, b)
        if id(holder) not in cache:
            cache[id(holder)] = computed(holder, "white-space", rules, unknown_applies=False)
        if cache[id(holder)] not in ("nowrap", "pre"):
            around = "".join(ch for ch, _ in t.text[max(0, i - 40) : i + 12])
            bad.append(
                f"{' '.join(around.split())!r} in <{holder.tag} class={holder.attrs.get('class')!r}>"
            )
    return bad


def signed_figures(html: str) -> int:
    t = tree(html)
    return sum(
        1 for i in range(len(t.text) - 1) if t.text[i][0] in SIGNS and t.text[i + 1][0] == RUPEE
    )


# --- the pages ---------------------------------------------------------------------------------


@pytest.fixture()
def pages() -> dict[str, str]:
    app = create_app()
    client = sign_up(TestClient(app), app.state.engine, "N-1183", "phone349")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    client.post(
        "/budget",
        data={
            "csrf_token": token_for(client),
            "value": "2",
            "unit": "PCT",
            "capital_amount": "200000",
            "effective_from": "2025-01-01",
        },
    )
    out = {}
    for key in KEYS:
        r = client.get(f"/mirror/fact/{key}")
        assert r.status_code == 200, (key, r.status_code)
        out[key] = r.text
    return out


def _made_up_loss() -> PreviousResult:
    return PreviousResult(
        book="Crude options",
        state="loss",
        record_ids=("t1", "t2", "t3"),
        record_net=Decimal("-48210.40"),
        record_band=None,
        reached=True,
        then_ids=("t2", "t3"),
        then_net=Decimal("-12345.67"),
        then_band=None,
    )


def _hidden_lines(row: dict) -> str:
    """The two sentences hidden.html writes for one row, as it writes them."""
    return (
        f'<p class="body">On your record: {row["record"]} {row["record_words"]}.</p>'
        f'<p class="body">Choosing with only what you knew then: {row["then"]} {row["then_words"]}.</p>'
    )


def test_there_are_twenty_two_fact_pages():
    # 17 when the ticket was raised; the size-after-a-loss fact (996) made it 18 and the minute
    # before you bought (899) made it 19; best days beside worst (1224, gate line 6) made it 20.
    # How long you held made it 21 and Your strikes and expiries makes it 22 (changed by hand).
    assert len(KEYS) == 22


def test_the_hiding_pages_figures_at_a_made_up_loss_are_each_one_non_breaking_figure():
    row = scope_facts._previous_rows({"previous_result": [_made_up_loss()]})["Crude options"][0]
    # -48,210.40 is under half: -₹48,210. -12,345.67 is past half: away from zero, -₹12,346.
    for figure, written in (("record", "−₹48,210"), ("then", "−₹12,346")):
        html = str(row[figure])
        unit = re.search(r'<span class="num num--loss">(.*?)</span>', html, flags=re.DOTALL)
        assert unit, f"{figure}: {html}"
        assert re.sub(r"<[^>]+>", "", unit.group(1)) == written, (figure, html)
    for width in WIDTHS:
        assert parted_figures(_hidden_lines(row), width) == []


def test_no_sign_on_any_fact_page_can_part_from_its_rupee_sign(pages):
    assert signed_figures(pages["hidden"]) >= 2, "the record draws the figures Megha read"
    assert "Choosing with only what you knew then:" in pages["hidden"]
    assert sum(signed_figures(html) for html in pages.values()) >= 50
    parted = {
        f"{key}@{width}": found
        for key in KEYS
        for width in WIDTHS
        if (found := parted_figures(pages[key], width))
    }
    assert parted == {}


TRADES_TITLE = re.compile(r'<div class="trades__title">.*?</div>', re.DOTALL)


def test_a_trade_lists_day_net_is_unbreakable_and_drawn_as_the_kit_draws_it(pages):
    """The kit draws a day's "N trades · −₹X" plain: no figure face, no red or green. It stays
    so, and only cannot part its sign from its rupees."""
    titles = [
        t
        for key in ("worst-days", "money", "run", "busiest")
        for t in TRADES_TITLE.findall(pages[key])
    ]
    assert titles and any(RUPEE in t for t in titles), "the record draws trade lists with a net"
    assert [t for t in titles if re.search(r'class="[^"]*\bnum\b', t)] == []
    assert [t for t in titles if "num--" in t] == []
    for key in ("worst-days", "money", "run", "busiest"):
        for width in WIDTHS:
            assert [p for p in parted_figures(pages[key], width) if "trades ·" in p] == [], (
                key,
                width,
            )


def _book_cells(html: str) -> list[Node]:
    cells = []

    def walk(n: Node):
        for c in n.children:
            if (
                c.tag == "td"
                and "table__text" in c.classes
                and any(a.tag == "table" and "math__table" in a.classes for a in c.chain())
            ):
                cells.append(c)
            walk(c)

    walk(tree(html).root)
    return cells


def test_the_math_pages_book_names_wrap_only_at_their_spaces_and_scroll_in_their_box(pages):
    html = pages["math"]
    cells = _book_cells(html)
    assert cells, "the math page draws its per-book table"
    assert "Crude options" in html
    bad = []
    for width in WIDTHS:
        rules = _rules(width)
        for cell in cells:
            wrap = computed(cell, "overflow-wrap", rules, unknown_applies=True)
            brk = computed(cell, "word-break", rules, unknown_applies=True)
            if wrap in ("anywhere", "break-word") or brk in ("break-all", "break-word"):
                bad.append((width, cell.attrs.get("class"), wrap, brk))
    assert bad == []
    # A name that can't fit at its spaces makes its table scroll in its labelled box (#322).
    assert re.search(
        r'<div class="table-scroll" role="region" aria-labelledby="[^"]+" tabindex="0">\s*'
        r'<table class="table math__table',
        html,
    )


# --- gate 1 at a made-up loss, on the page as rendered ----------------------------------------


def _demo_client():
    app = create_app()
    client = sign_up(TestClient(app), app.state.engine, "N-1183", "phone349b")
    client.post("/upload/demo", data={"csrf_token": token_for(client)})
    return client


def test_the_hiding_page_as_rendered_at_a_made_up_loss_writes_each_figure_whole(monkeypatch):
    made_up = [
        _made_up_loss(),
        PreviousResult(
            book="NIFTY options",
            state="loss",
            record_ids=("n1", "n2"),
            record_net=Decimal("-7020.00"),
            record_band=None,
            reached=True,
            then_ids=("n2",),
            then_net=Decimal("-3105.00"),
            then_band=None,
        ),
    ]
    monkeypatch.setattr(mx, "previous_result_figures", lambda *a, **k: made_up)
    html = _demo_client().get("/mirror/fact/hidden").text
    text = re.sub(r"<[^>]+>", "", html)
    for written in ("−₹48,210", "−₹12,346", "−₹7,020", "−₹3,105"):  # rounded as above
        assert written in text, written
        unit = re.search(
            r'<span class="num num--loss">((?:(?!</span>).)*?' + written[2:] + r".*?)</span>",
            html,
            flags=re.DOTALL,
        )
        assert unit and re.sub(r"<[^>]+>", "", unit.group(1)).startswith("−₹"), (written, unit)
    assert "Choosing with only what you knew then: " in text
    for width in WIDTHS:
        assert parted_figures(html, width) == [], width


# --- gate 3 on a made-up record with long book names -------------------------------------------

LONG_NAMES = ("NIFTY BANK options", "NIFTY MIDCAP SELECT options", "NIFTYNXT50 options")


def _long_named(trip, _original=mx.trade_book):
    """The demo's books renamed: crude as CRUDEOIL, NIFTY's trades shared out over three long
    names, by the trade's own number so every run names it alike."""
    if not trip.is_option:
        return _original(trip)
    if mx.book_of(trip.symbol) == "crude":
        return "CRUDEOIL options"
    return LONG_NAMES[sum(map(ord, trip.trip_id)) % 3]


@pytest.fixture()
def long_named(monkeypatch) -> dict[str, str]:
    monkeypatch.setattr(mx, "trade_book", _long_named)
    client = _demo_client()
    return {path: client.get(path).text for path in ("/mirror/fact/math", "/mirror/chapter/2")}


def test_a_long_book_name_on_the_math_page_wraps_only_at_its_spaces_in_its_box(long_named):
    html = long_named["/mirror/fact/math"]
    for name in ("CRUDEOIL options", *LONG_NAMES):
        assert name in html, name
    cells = _book_cells(html)
    assert cells
    for width in WIDTHS:
        rules = _rules(width)
        for cell in cells:
            assert computed(cell, "overflow-wrap", rules, unknown_applies=True) not in (
                "anywhere",
                "break-word",
            )
            assert computed(cell, "word-break", rules, unknown_applies=True) not in (
                "break-all",
                "break-word",
            )
    tables = re.findall(
        r'(<div class="table-scroll"[^>]*>\s*)?<table class="table math__table', html
    )
    assert tables and all(tables), "every per-book table on the fact page sits in its scroll box"
    for box in re.findall(
        r'<div class="table-scroll" role="region" aria-labelledby="([^"]+)" tabindex="0">\s*'
        r'<table class="table math__table',
        html,
    ):
        assert f'id="{box}"' in html, box


def test_chapter_twos_card_keeps_its_fallback_and_holds_no_scroll_box_inside_its_link(long_named):
    html = long_named["/mirror/chapter/2"]
    assert "NIFTY MIDCAP SELECT options" in html
    cards = [c for c in _book_cells(html) if any("table--card" in a.classes for a in c.chain())]
    assert cards, "chapter 2 draws the math card's table"
    for width in WIDTHS:
        rules = _rules(width)
        assert {computed(c, "overflow-wrap", rules, unknown_applies=False) for c in cards} == {
            "anywhere"
        }
    for card in re.findall(r'<a class="story-card[^"]*"[^>]*>.*?</a>', html, flags=re.DOTALL):
        if "table--card" in card:
            assert "tabindex" not in card and "table-scroll" not in card
