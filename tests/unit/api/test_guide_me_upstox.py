"""The Upstox connect tab carries "Guide me" (the same mechanism as the upload tab's,
from the shared Guide me macros), opening https://account.upstox.com/developer/apps beside Scope, with the blocked-window line.
The button words and the blocked line are the ones already signed for the upload tab."""

from __future__ import annotations

import re
from html import unescape

import pytest

from tests.helpers.upstox_fake import as_if_read


@pytest.fixture(autouse=True)
def _upstox_read(monkeypatch):
    """Changed by hand: connect is offered only while Scope reads Upstox's trades (ruling of
    19 Dec), so these tests of the connection run as once it does."""
    as_if_read(monkeypatch)


URL = "https://account.upstox.com/developer/apps"


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_the_upstox_connect_tab_has_guide_me_with_the_blocked_line(client):
    """Changed by hand for 1351: the tab is the one Connect frame, whose docked guide opens the
    same page in a new tab (as Dhan's does, test_guide_me_connect.py). It keeps the hidden
    button, the blocked-window line and its plain link; the side window's button is gone."""
    html = client.get("/connect/upstox").text
    button = re.search(r"<button\b[^>]*data-guide-open[^>]*>(.*?)</button>", html, re.DOTALL)
    assert button, "the connect tab has a guide button"
    assert " hidden" in button.group(0), "without a script there is only the plain link"
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    assert "data-guide-me" not in main, "the side window's button is gone from it"
    guide = re.search(r"<section\b[^>]*data-connect-guide[^>]*>", html)
    assert guide and f'data-url="{URL}"' in guide.group(0)
    blocked = re.search(
        r'<p\b[^>]*class="[^"]*guide__blocked[^"]*"[^>]*>(.*?)</p>', html, re.DOTALL
    )
    assert blocked and " hidden" in blocked.group(0)
    assert "Your browser kept Upstox from opening." in said(blocked.group(1))
    assert f'href="{URL}"' in blocked.group(1)
    assert re.search(r'<script src="/static/js/connect-guide\.js', html)
