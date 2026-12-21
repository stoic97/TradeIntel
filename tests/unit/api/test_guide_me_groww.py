"""The Groww connect tab carries "Guide me" (the same mechanism as the upload tab's,
from the shared Guide me macros), opening https://groww.in/trade-api/api-keys beside Scope, with the blocked-window line.
The button words and the blocked line are the ones already signed for the upload tab."""

from __future__ import annotations

import re
from html import unescape

URL = "https://groww.in/trade-api/api-keys"


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_the_groww_connect_tab_has_guide_me_with_the_blocked_line(client):
    """Changed by hand for 1351: the tab is the one Connect frame, whose docked guide opens the
    same page in a new tab (as Dhan's does, test_guide_me_connect.py). It keeps the hidden
    button, the blocked-window line and its plain link; the side window's button is gone."""
    html = client.get("/connect/groww").text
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
    assert "Your browser kept Groww from opening." in said(blocked.group(1))
    assert f'href="{URL}"' in blocked.group(1)
    assert re.search(r'<script src="/static/js/connect-guide\.js', html)


# Review of 19 Dec: Groww's connect page existed, but its upload tab had no connect tab beside it
# (Dhan's, Zerodha's and Upstox's did), so a trader on step 2 never saw Groww's connect.
TABS = 'aria-label="How to add your trades"'


def test_growws_upload_tab_has_a_connect_tab_beside_it(client):
    # Changed by hand on merging 1334: the shared strip's words, and mode=upload names the tab.
    page = client.get("/upload?broker=groww&mode=upload")
    assert TABS in page.text
    assert '<a class="broker-tabs__tab" href="/connect/groww">Connect broker</a>' in page.text
