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
    html = client.get("/connect/groww").text
    button = re.search(r"<button\b[^>]*data-guide-me[^>]*>(.*?)</button>", html, re.DOTALL)
    assert button, "the connect tab has a Guide me button"
    assert said(button.group(1)) == "Guide me"
    assert " hidden" in button.group(0), "without a script there is only the plain link"
    assert f'data-url="{URL}"' in button.group(0)
    blocked = re.search(
        r'<p\b[^>]*class="[^"]*guide__blocked[^"]*"[^>]*>(.*?)</p>', html, re.DOTALL
    )
    assert blocked and " hidden" in blocked.group(0)
    assert "Your browser kept Groww from opening." in said(blocked.group(1))
    assert f'href="{URL}"' in blocked.group(1)
    script = "".join(re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.DOTALL))
    assert "window.open(" in script and "opener = null" in script and "matchMedia" in script


# Review of 19 Dec: Groww's connect page existed, but its upload tab had no connect tab beside it
# (Dhan's, Zerodha's and Upstox's did), so a trader on step 2 never saw Groww's connect.
TABS = 'aria-label="How to add your trades"'


def test_growws_upload_tab_has_a_connect_tab_beside_it(client):
    # Changed by hand on merging 1334: the shared strip's words, and mode=upload names the tab.
    page = client.get("/upload?broker=groww&mode=upload")
    assert TABS in page.text
    assert '<a class="broker-tabs__tab" href="/connect/groww">Connect broker</a>' in page.text
