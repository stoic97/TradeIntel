"""Step 3, Sync & review, for tests: a made-up OAuth broker and the page read as text.

No real broker is called. The OAuth broker is a stub entered in the sync registry under a
broker's key (so it takes that broker's name and its registry flags): its sign-in page is an
address on a reserved, never-resolving domain, and its callback is a small route mounted on the
test's own app that does what an OAuth broker's callback must do with the sync's helpers.
"""

from __future__ import annotations

import html as html_lib
import re
from urllib.parse import quote

from fastapi import APIRouter, Request

from services.production.api.routes_identity import current_trader
from services.production.db.session import make_session

try:
    from services.production.api import broker_fetch as bf
    from services.production.api import connect_sync as cy
except ImportError:  # the RED commit: step 3 does not exist yet
    cy = None  # type: ignore[assignment]

STATE = "made-up-state-for-tests"
"""What the stub's sign-in carries and its callback checks, as an OAuth broker's state does."""
LOGIN = "https://broker.invalid/sign-in"
CAME = (2, "2026-10-14", "2026-10-14")
"""What the stub's sync says it brought: two trades on one day, made up."""


def login_url(key: str) -> str:
    return f"{LOGIN}?broker={key}&state={quote(STATE)}"


def stub_flow(key: str, *, outcome: str | None = None, came=CAME, login: bool = True):
    """A broker that connects by signing in on its own site (or by token, ``login=False``),
    whose sync ticks every part and brings ``came``."""
    assert cy is not None, "the sync registry exists"

    def run(request, sess, trader, progress):
        for part in bf.PARTS:
            progress(part)
        return (outcome or bf.DONE), came

    def sign_in(request, sess, trader):
        return login_url(key)

    return cy.Flow(
        key, run, reconnect=f"/connect/{key}?again=1", login_url=sign_in if login else None
    )


def mount_callback(app, key: str) -> None:
    """The stub broker's callback on the test's app: a state it can't match is a lost sign-in,
    a status other than success is the broker saying no, else the key is kept and the sync
    starts, as an OAuth broker's own callback does with ``connect_sync``'s helpers."""
    assert cy is not None, "the sync registry exists"
    router = APIRouter()

    @router.get(f"/connect/{key}/callback")
    def callback(request: Request):
        params = request.query_params
        if params.get("state") != STATE:
            return cy.sign_in_lost(request, key)
        if params.get("status") != "success":
            return cy.said_no(request, key, params.get("status", ""))
        with make_session(request.app.state.engine) as sess:
            trader = current_trader(request, sess)
            assert trader is not None
            return cy.signed_in(request, trader, key)

    app.include_router(router)
    # Ahead of the app's own routes: a broker whose real connect is on main (Zerodha's) has its
    # own callback at this path, which would otherwise answer first.
    app.router.routes.insert(0, app.router.routes.pop())


def said(page: str) -> str:
    """What a trader reads: tags, scripts and styles out, entities in, spaces joined."""
    page = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", page, flags=re.DOTALL)
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def current_step(page: str) -> str:
    """The step bar's step marked current, by its label."""
    bar = re.search(r'<ol class="steps-bar".*?</ol>', page, re.DOTALL)
    assert bar, "the page has the step bar"
    now = re.search(r'<li[^>]*aria-current="step"[^>]*>(.*?)</li>', bar.group(0), re.DOTALL)
    assert now, "one step is current"
    return said(now.group(1))


def links(page: str) -> dict[str, str]:
    """Each link's words and where it goes."""
    return {
        said(m.group(2)): html_lib.unescape(m.group(1))
        for m in re.finditer(r'<a\b[^>]*\bhref="([^"]*)"[^>]*>(.*?)</a>', page, re.DOTALL)
    }


def checklist(page: str) -> list[tuple[str, str]]:
    """The Syncing checklist: each part's words (without its detail line) and its state: done,
    now or waiting."""
    return [
        (said(m.group(2)), m.group(1))
        for m in re.finditer(
            r'<li class="sync-list__item sync-list__item--(\w+)"[^>]*>.*?'
            r'<span class="sync-list__text">(.*?)<span',
            page,
            re.DOTALL,
        )
    ]
