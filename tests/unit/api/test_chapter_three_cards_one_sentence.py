"""TICKET-1142: chapter 3's cards for back-in, same-way and next-day each read as one sentence.

A story card is itself a link. HTML allows no link inside a link: a browser meeting a second
``<a>`` closes the first one there, so a figure linked inside a card ends the card at that figure
and the rest of the sentence falls out of it, each piece on its own line. The page is therefore
read here the way a browser reads it: the standard library's parser keeps nested links nested, so
``Page`` adds that one rule. The trades are made up (tests/helpers/what_you_do_next's) or the demo file's.
"""

from __future__ import annotations

from html.parser import HTMLParser

import pytest

from tests.helpers.what_you_do_next import NEW, PAIRS, big_days, demo_client, facts_of

VOID = {"br", "hr", "img", "input", "meta", "link"}


@pytest.fixture()
def demo():
    return demo_client()


class Node:
    def __init__(self, tag: str, attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def has(self, name: str) -> bool:
        return name in (self.attrs.get("class") or "").split()

    def all(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.all()

    def text(self) -> str:
        return "".join(c.text() if isinstance(c, Node) else c for c in self.children)

    def said(self) -> str:
        return " ".join(self.text().split())


class Page(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.open = [self.root]
        self.feed(html)
        self.close()

    def _close(self, tag: str) -> None:
        for i in range(len(self.open) - 1, 0, -1):
            if self.open[i].tag == tag:
                del self.open[i:]
                return

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._close("a")  # the browser's rule: a link ends where the next one starts
        node = Node(tag, attrs)
        self.open[-1].children.append(node)
        if tag not in VOID:
            self.open.append(node)

    def handle_startendtag(self, tag, attrs):
        self.open[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        self._close(tag)

    def handle_data(self, data):
        self.open[-1].children.append(data)


def one(nodes, what: str) -> Node:
    found = list(nodes)
    assert len(found) == 1, f"{what}: {len(found)} found"
    return found[0]


def card_for(root: Node, key: str) -> Node:
    return one(
        (
            n
            for n in root.all()
            if n.tag == "a"
            and n.has("story-card")
            and n.attrs.get("href", "").split("?")[0] == f"/mirror/fact/{key}"
        ),
        f"{key} card",
    )


def assert_one_sentence(card: Node, sentence: str, figures: list[str]) -> None:
    paragraph = one((n for n in card.all() if n.has("mirror")), "the card's sentence paragraph")
    assert paragraph.said() == sentence
    assert [n.said() for n in paragraph.all() if n.has("num")] == figures
    assert not [n for n in paragraph.all() if n.tag not in ("span",)], "only inline spans inside"
    assert any(n.has("story-card__foot") for n in card.all()), "the card ends before its foot"


@pytest.mark.parametrize("key", NEW)
def test_the_cards_sentence_is_one_paragraph_with_its_figures_inside(demo, key):
    fact = Page(demo.get(f"/mirror/fact/{key}").text).root
    head = one((n for n in fact.all() if n.has("fact__head")), "the fact page's head")
    said = next(n for n in head.all() if n.tag == "p" and n.has("mirror"))
    figures = [n.said() for n in said.all() if n.has("num")]
    assert len(figures) >= 2
    assert any(n.has("figure-link") for n in said.all()), "the fact page's figures open trades"

    chapter = Page(demo.get("/mirror/chapter/3").text).root
    assert_one_sentence(card_for(chapter, key), said.said(), figures)


@pytest.mark.parametrize(
    "key, record", [("back-in", PAIRS), ("same-way", PAIRS), ("next-day", big_days())]
)
def test_a_small_records_card_is_one_paragraph_too(key, record):
    """Under thirty a group the sentences are others, with their own linked figures."""
    from services.production.api.app import TEMPLATES

    f = {
        **facts_of(record)[key],
        "title": "T",
        "href": f"/mirror/fact/{key}",
        "figure": 1,
        "noun": "trades",
        "trade_count": 1,
        "state": None,
        "chart": None,
    }
    line = Page(f"<p>{f['line']}</p>").root
    figures = [n.said() for n in line.all() if n.has("num")]
    html = TEMPLATES.env.get_template(f"scope/cards/{key}.html").render(number=1, f=f)
    assert_one_sentence(card_for(Page(html).root, key), line.said(), figures)


@pytest.mark.parametrize("n", (1, 2, 3, 4))
def test_no_story_card_holds_a_link(demo, n):
    html = demo.get(f"/mirror/chapter/{n}").text
    cards = [part.split("</a>\n", 1)[0] for part in html.split('<a class="story-card')[1:]]
    assert cards
    for card in cards:
        inside = card.split("story-card__foot")[0]
        assert "<a " not in inside, card.split(">", 1)[0]
