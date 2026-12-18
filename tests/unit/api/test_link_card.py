"""TICKET-1260: a pasted link shows what Scope is.

The door, the sign-in screen and the sample's home carry Open Graph and Twitter card tags: the
name "PlusEV Scope", the door's one sentence and one image, the app icon already in the repo.
No signed-in page carries them, every page still says noindex, nofollow, and no image was added
under static/.

The sentence is pinned here as literal text, the words Pawan signed on TICKET-1254 (18 Dec),
not read back from door.py: a change to either turns this red until the signed text is here.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from services.production.api.scope_map import FACTS
from tests.helpers import worlds

# Signed by Pawan on TICKET-1254, 18 Dec 2026; typed here, not imported.
SENTENCE = (
    "Scope reads your broker's trade file and shows where your results came from, trade by trade."
)
NAME = "PlusEV Scope"
IMAGE = "/static/icons/app-icon-512.png"
BASE = "http://testserver"  # TestClient's origin, which request.base_url reports

PUBLIC = ("/", "/login", "/sample")
CARD_TAGS = (
    ("property", "og:title"),
    ("property", "og:description"),
    ("property", "og:image"),
    ("property", "og:type"),
    ("property", "og:url"),
    ("name", "twitter:card"),
    ("name", "twitter:title"),
    ("name", "twitter:description"),
    ("name", "twitter:image"),
)
META = re.compile(r"<meta\s+([^>]*?)/?>", re.S)
ATTR = re.compile(r'([\w:-]+)="([^"]*)"')
ROOT = Path(__file__).resolve().parents[3]


def head(page: str) -> str:
    return page.split("<head>", 1)[1].split("</head>", 1)[0]


def metas(page: str) -> list[dict[str, str]]:
    """Every <meta> in the page's <head>, its attributes unescaped."""
    return [
        {k: html.unescape(v) for k, v in ATTR.findall(m.group(1))}
        for m in META.finditer(head(page))
    ]


def tag(page: str, kind: str, key: str) -> list[str]:
    return [m.get("content", "") for m in metas(page) if m.get(kind) == key]


def card(page: str) -> dict[str, str]:
    """The card's tags, each said exactly once."""
    found = {}
    for kind, key in CARD_TAGS:
        values = tag(page, kind, key)
        assert len(values) == 1, f"{key}: {values}"
        found[key] = values[0]
    return found


def any_card_tag(page: str) -> list[str]:
    return [
        m.get("property") or m.get("name")
        for m in metas(page)
        if (m.get("property") or "").startswith("og:")
        or (m.get("name") or "").startswith("twitter:")
    ]


@pytest.fixture()
def visitor(client):
    """Someone signed out: the folder's client with its session cookie dropped."""
    client.cookies.clear()
    return client


@pytest.fixture()
def trader(engine):
    """The contract trader, signed in, with his whole history (the Mirror's record)."""
    return worlds.client_of(worlds.mirror_contract(0), engine)


@pytest.mark.parametrize("path", PUBLIC)
def test_each_signed_out_page_carries_the_card(visitor, path):
    response = visitor.get(path, follow_redirects=False)
    assert response.status_code == 200
    tags = card(response.text)
    assert tags["og:title"] == NAME
    assert tags["twitter:title"] == NAME
    assert tags["og:description"] == SENTENCE
    assert tags["twitter:description"] == SENTENCE
    assert tags["og:type"] == "website"
    # The icon is square (512 x 512), so the small card, not the wide one.
    assert tags["twitter:card"] == "summary"


@pytest.mark.parametrize("path", PUBLIC)
def test_the_image_is_the_app_icon_at_an_absolute_address(visitor, path):
    tags = card(visitor.get(path).text)
    for key in ("og:image", "twitter:image"):
        assert tags[key] == BASE + IMAGE, key
    assert visitor.get(IMAGE).status_code == 200
    assert (ROOT / "services/production/api" / IMAGE.lstrip("/")).is_file()


@pytest.mark.parametrize("path", PUBLIC)
def test_the_address_is_absolute_and_carries_no_query(visitor, path):
    tags = card(visitor.get(path + "?utm_source=x&said=a").text)
    assert tags["og:url"] == BASE + path


@pytest.mark.parametrize("path", PUBLIC)
def test_the_card_carries_no_figure(visitor, path):
    tags = card(visitor.get(path).text)
    for key in ("og:title", "og:description", "twitter:title", "twitter:description"):
        assert not re.search(r"[\d₹%]", tags[key]), (key, tags[key])


def test_a_signed_in_trader_on_the_sample_still_gets_its_card(trader):
    assert card(trader.get("/sample").text)["og:description"] == SENTENCE


def test_no_signed_in_page_carries_the_card(trader):
    fact = next(iter(FACTS))
    for path in ("/", "/numbers", "/mirror", f"/mirror/fact/{fact}"):
        response = trader.get(path, follow_redirects=False)
        assert response.status_code == 200, path
        assert any_card_tag(response.text) == [], path


@pytest.mark.parametrize("path", PUBLIC)
def test_every_signed_out_page_still_says_noindex_nofollow(visitor, path):
    assert tag(visitor.get(path).text, "name", "robots") == ["noindex, nofollow"]


def test_every_signed_in_page_still_says_noindex_nofollow(trader):
    fact = next(iter(FACTS))
    for path in ("/", "/numbers", "/mirror", f"/mirror/fact/{fact}"):
        assert tag(trader.get(path).text, "name", "robots") == ["noindex, nofollow"], path


IMAGE_TYPES = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp", ".tif", ".tiff"}
)


BROKER_MARKS = "services/production/api/static/img/brokers/"


def test_no_image_was_added_under_static():
    """docs/design/README.md: images stay out of git. The card uses the icon already there.
    Only image files count: stylesheets and scripts under static/ are added as pages need them.
    A broker's mark listed with its source in docs/design/broker_logos.md is the one exception."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not on PATH")
    probe = subprocess.run(
        [git, "rev-parse", "--verify", "--quiet", "origin/main"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip("origin/main is not in this checkout")
    added = subprocess.run(
        [
            git,
            "diff",
            "--name-status",
            "--diff-filter=A",
            "origin/main",
            "--",
            "services/production/api/static",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    # Images only: a page's new stylesheet or script under static/ is not an image (#404, #405).
    # A broker's mark is a product asset the app serves, not a design image: allowed under
    # static/img/brokers/ when docs/design/broker_logos.md lists it with its source.
    listed = ROOT / "docs" / "design" / "broker_logos.md"
    sources = listed.read_text(encoding="utf-8") if listed.exists() else ""
    images = [
        path
        for path in (line.split("\t", 1)[1] for line in added.stdout.splitlines() if line.strip())
        if Path(path).suffix.lower() in IMAGE_TYPES
        and not (path.startswith(BROKER_MARKS) and f"| {Path(path).name} |" in sources)
    ]
    assert images == []
