"""TICKET-1169: every fact page fits a 390 px phone, and the path line stays a path.

Raised by the founder's review of 5 Dec: chapter 1's three fact pages (hidden, money, worst
days) were 548, 497 and 466 px wide on a 390 px phone, because the path line ("Scope >
Where your results came from > What your tradebook has been hiding") stayed on one line and
the rail's path, a flex item, could not shrink below it. The rail's rules from 1178 (the path
may shrink, its crumbs wrap) fixed those three; this pins it for every fact page, not three.

Whether a page fits is a browser fact, measured on the PR in headless Chromium at 390 and 360
px on the demo record, every fact page, before and after. Pinned here, on every fact page as
rendered from the synthetic record: the path is in the rail and its crumbs are the kit's
(each part that was a link is still a link, with the kit's 44 px tap height); the rail's path
may shrink and its crumbs wrap; nothing outside its own labelled scroll box carries a fixed
width wider than the phone. Tables are not pinned here: the small ones on math, size and the
rest fit 360 px as they are (measured), and the wide ones are boxed and pinned under 1178.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from services.production.api.scope_map import CHAPTERS, FACTS
from tests.helpers.form_token import token_for
from tests.helpers.upload import sign_up

PHONE = 390
CSS_DIR = Path("services/production/api/static/css")


def _css(name: str) -> str:
    return re.sub(r"/\*.*?\*/", "", (CSS_DIR / name).read_text(encoding="utf-8"), flags=re.DOTALL)


APP_CSS = _css("app.css")
KIT_CSS = _css("components.css")
BLOCKS = re.findall(r"([^{}]+)\{([^{}]*)\}", KIT_CSS + "\n" + APP_CSS)
SCROLLERS = {
    sel.strip()[1:]
    for sel, body in BLOCKS
    if re.fullmatch(r"\s*\.[\w-]+\s*", sel) and re.search(r"overflow-x:\s*auto", body)
}
WIDTH = re.compile(r"(?<![\w-])(?:min-width|width)\s*:\s*(\d+(?:\.\d+)?)px")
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


def rule(selector: str, css: str) -> str:
    return " ".join(
        body
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if selector in [x.strip() for x in sel.split(",")]
    )


class _Walk(HTMLParser):
    """Fixed widths over the phone that are not inside a labelled scroll box."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []
        self.loose: list[str] = []

    def _look(self, tag: str, attrs: dict[str, str | None]) -> bool:
        classes = set((attrs.get("class") or "").split())
        box = bool(classes & SCROLLERS) and bool(
            attrs.get("aria-label") or attrs.get("aria-labelledby")
        )
        if not any(b for _, b in self.stack):
            where = f"<{tag} class={attrs.get('class')!r}>"
            if any(float(px) > PHONE for px in WIDTH.findall(attrs.get("style") or "")):
                self.loose.append(f"{where} style={attrs['style']!r}")
            m = re.fullmatch(r"(\d+(?:\.\d+)?)(px)?", (attrs.get("width") or "").strip())
            if m and float(m.group(1)) > PHONE:
                self.loose.append(f"{where} width={attrs['width']!r}")
        return box

    def handle_starttag(self, tag, attrs):
        box = self._look(tag, dict(attrs))
        if tag not in VOID:
            self.stack.append((tag, box))

    def handle_startendtag(self, tag, attrs):
        self._look(tag, dict(attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


@pytest.fixture()
def rendered(engine) -> dict[str, str]:
    client = sign_up(TestClient(create_app()), engine, "N-1169", "phone390")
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
    for key in FACTS:
        r = client.get(f"/mirror/fact/{key}")
        assert r.status_code == 200, (key, r.status_code)
        out[key] = r.text
    return out


def test_every_fact_page_draws_its_path_in_the_rail_with_its_links(rendered):
    bad = []
    for key, html in rendered.items():
        rail = html[html.find('class="rail"') :]
        crumbs = re.search(
            r'<span class="path__crumbs[^"]*">(.*?)</span>\s*</nav>', rail, re.DOTALL
        )
        if 'class="rail"' not in html or not crumbs:
            bad.append((key, "no path in the rail"))
            continue
        links = re.findall(r'<a class="path__link" href="([^"]+)"', crumbs.group(1))
        # A page named as its chapter is in the path once: the chapter is not a link of its own.
        once = any(c.name == f.title for c in CHAPTERS for f in c.facts if f.key == key)
        want = ["/mirror"] if once else ["/mirror", links[-1]]
        if links != want or not links[-1].startswith("/mirror"):
            bad.append((key, links))
        if 'aria-current="page"' not in crumbs.group(1):
            bad.append((key, "no current part"))
    assert bad == []


def test_the_paths_links_keep_the_kits_44_px_tap_height():
    assert "min-height: var(--tap-min)" in rule(".path__link", KIT_CSS)
    assert re.search(r"--tap-min:\s*44px", (CSS_DIR / "tokens.css").read_text(encoding="utf-8"))


def test_the_rails_path_may_shrink_and_its_crumbs_wrap():
    assert "min-width: 0" in rule(".rail .path", APP_CSS)
    assert "flex-wrap: wrap" in rule(".rail .path__crumbs", APP_CSS)


@pytest.mark.parametrize("key", list(FACTS))
def test_nothing_on_a_fact_page_is_wider_than_a_phone_outside_its_own_scroll_box(rendered, key):
    walk = _Walk()
    walk.feed(rendered[key])
    walk.close()
    assert walk.loose == []
