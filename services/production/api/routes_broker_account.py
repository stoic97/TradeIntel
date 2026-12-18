"""Step 3's two actions from the broker chip: Fetch now, and the page that asks before Disconnect.

``POST /connect/dhan/fetch`` runs the same fetch as opening Scope, with no wait since the last
one, and only if none is running (``broker_fetch.fetch_now``). It sends him back to the page he
tapped it on, with one word for what happened; that page says it in a sentence. A key that has
ended sends him to connect again, as a visit does.

``GET /connect/dhan/disconnect`` asks once, on a page of its own, with no browser pop-up. The
answer posts to the connect page's own disconnect, which deletes the key.
"""

from __future__ import annotations

from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from services.production.api import broker_chip, broker_fetch, brokers
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db.session import make_session

router = APIRouter()

BROKER = broker_fetch.BROKER


def _back(back: str) -> str:
    """A path on this site only: anything with a scheme, a host or a leading // goes home."""
    parts = urlsplit(back or "/")
    if parts.scheme or parts.netloc or not back.startswith("/") or back.startswith("//"):
        return "/"
    return parts.path or "/"


@router.post("/connect/dhan/fetch")
def fetch_now(request: Request, csrf_token: str = Form(None), back: str = Form("/")):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
        answer = broker_fetch.fetch_now(request, sess, trader)
    if answer == broker_fetch.AGAIN:
        return RedirectResponse(broker_fetch.RECONNECT, status_code=303)
    if answer == broker_fetch.NONE:
        return RedirectResponse("/connect/dhan", status_code=303)
    query = urlencode({"fetch": answer, "broker": BROKER})
    return RedirectResponse(f"{_back(back)}?{query}", status_code=303)


@router.get("/connect/dhan/disconnect", response_class=HTMLResponse)
def ask_before_disconnect(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        if not has_diagnosis_consent(sess, trader):
            return RedirectResponse("/consent", status_code=303)
    name = brokers.BY_KEY[BROKER].name
    return page(
        request,
        "connect/disconnect.html",
        title=broker_chip.DISCONNECT.format(broker=name),
        ask=broker_chip.ASK.format(broker=name),
        where=broker_chip.WHERE[BROKER],
    )
