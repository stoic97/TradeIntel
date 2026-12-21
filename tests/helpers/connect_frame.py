"""The Connect tab's frame drawn for one broker, and its page read as text (TICKET-1333).

Only Dhan's connect page has a route on main; Zerodha's, Upstox's and Groww's routes come with
their own pull requests. So the frame is drawn here straight from its macro, through the app's
own template set-up, with the registry entry for any of the four brokers.
"""

from __future__ import annotations

import re
from html import unescape

from tests.unit.api.templating import template_env

try:
    from services.production.api import connect_guides
except ImportError:  # the RED commit: the registry does not exist yet
    connect_guides = None  # type: ignore[assignment]

BASE_URL = "http://testserver/"
BROKERS = ("dhan", "zerodha", "upstox", "groww")
"""The brokers whose Connect words this ticket signed. Not the list of brokers that connect: a
broker added later (Fyers is next, 1342) is one more registry entry and its route, and the
frame's tests that are not about words run over ``registry_keys()``."""


def registry_keys() -> tuple[str, ...]:
    """Every broker the Connect registry holds, however many."""
    assert connect_guides is not None, "the connect registry exists"
    return tuple(connect_guides.BY_BROKER)


PROBE = (
    '{% from "connect/_frame.html" import connect_frame with context %}'
    "<main>{{ connect_frame(f, error=error) }}</main>"
)


def frame(key: str) -> dict:
    assert connect_guides is not None, "the connect registry exists"
    return connect_guides.frame_for(key, BASE_URL)


def render_frame(key: str, error: object = None) -> str:
    """The frame's HTML for one broker, as its page would draw it; ``error`` is a refusal the
    route passes (a sentence, or a refusal with a link in it)."""
    env = template_env({"probe_connect.html": PROBE})
    return env.get_template("probe_connect.html").render(
        f=frame(key), csrf_token="probe", error=error
    )


def said(html: str) -> str:
    """What a trader reads: tags, scripts and styles out, entities in, spaces joined."""
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def inputs(html: str) -> dict[str, str]:
    """Each form input by its name, as its whole tag."""
    return {
        m.group(1): m.group(0)
        for m in re.finditer(r'<input\b[^>]*\bname="([^"]+)"[^>]*>', html)
        if m.group(1) not in ("csrf_token", "agree")
    }


def copy_buttons(html: str) -> dict[str, str]:
    """Each Copy button by the value it copies, as its whole tag."""
    return {
        unescape(m.group(1)): m.group(0)
        for m in re.finditer(r'<button\b[^>]*\bdata-copy="([^"]*)"[^>]*>', html)
    }


def submit_button(html: str) -> str:
    found = re.search(r'<button\b[^>]*type="submit"[^>]*>.*?</button>', html, re.DOTALL)
    assert found, "the form has a button"
    return found.group(0)


# ---------- the docked guide (TICKET-1339) ----------


def dock(html: str) -> str:
    """The docked guide's whole element, as the page draws it (hidden until its script runs)."""
    found = re.search(r"<section\b[^>]*\bdata-connect-guide\b[^>]*>.*?</section>", html, re.DOTALL)
    assert found, "the frame carries the docked guide"
    return found.group(0)


def open_tag(html: str) -> str:
    """The first tag of an element's HTML."""
    return html.split(">", 1)[0] + ">"


def attr(tag: str, name: str) -> str | None:
    """One attribute's value from a tag: None when it is absent, "" when it has no value."""
    found = re.search(r"\s" + re.escape(name) + r'(?:="([^"]*)")?(?=[\s>/])', tag)
    if not found:
        return None
    return unescape(found.group(1) or "")


def dock_steps(html: str) -> list[tuple[str, str]]:
    """Each of the guide's steps as (its opening tag, its inside), in order."""
    return [
        (m.group(1), m.group(2))
        for m in re.finditer(
            r"(<li\b[^>]*\bdata-guide-step\b[^>]*>)(.*?)</li>", dock(html), re.DOTALL
        )
    ]


# ---------- step 2's Authorize card (TICKET-1351) ----------


class SignInStarted:
    """A sign-in broker's press of Continue, followed through step 2's Authorize card: its
    ``headers["location"]`` is the broker's sign-in page the card sends him on to, as the
    press's own redirect was before the card. A press the route refused is returned as it is."""

    def __init__(self, answer, login: str) -> None:
        self.status_code = answer.status_code
        self.headers = {"location": login}
        self.text = answer.text


def through_authorize(him, answer):
    """Follow a press of Continue to the Authorize card, and read where the card goes next."""
    location = answer.headers.get("location", "") if answer.status_code == 303 else ""
    if not location.endswith("/authorize"):
        return answer
    card = him.get(location)
    found = re.search(r'<meta http-equiv="refresh" content="1;url=([^"]+)">', card.text)
    assert found, "the Authorize card moves on to the broker's sign-in page"
    return SignInStarted(answer, unescape(found.group(1)))
