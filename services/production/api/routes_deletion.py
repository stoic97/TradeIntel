"""Deleting your account, from the account page (PRD 3, PRD 10).

The consent screen promises this, so it is a button, not an email to the founder.
Two deliberate shapes:

**It asks twice, and the second time it says what cannot be undone.** Not a dark
pattern in reverse -- the page states plainly that looking at the data already
informed decisions about the engine, which no deletion reverses. Decision 21.

**The confirmation is shown, not sent.** There is no email service in v1 (ADR-007),
so the page that follows the deletion is the receipt. A trader who closes it has
still been told; the deletion record is what proves it happened.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError

from services.production.accounts import auth, deletion
from services.production.accounts.file_store import FileStore
from services.production.api.routes_identity import current_trader, page, require_csrf
from services.production.db.session import make_session

router = APIRouter()
log = logging.getLogger(__name__)

NOTHING_DELETED = (
    "Nothing was deleted. Something went wrong before it finished, so your "
    "account and your data are as they were. Try again in a minute."
)
"""New words, waiting for D9. Shown when a deletion fails and is rolled back."""


def _store(request: Request) -> FileStore:
    settings = request.app.state.settings
    return FileStore(settings.file_store, settings.file_key)


@router.get("/account/delete", response_class=HTMLResponse)
def delete_form(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        return page(request, "delete_confirm.html", title="Delete everything")


@router.post("/account/delete")
def delete_submit(
    request: Request,
    understood: str = Form(None),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)

        trader_id = trader.id
        if understood is None:
            return page(
                request,
                "delete_confirm.html",
                status_code=400,
                title="Delete everything",
                error="Tick the box if you want this done.",
            )

        try:
            record = deletion.delete_trader(sess, _store(request), trader=trader)
            removed = record.what_removed
            retained = record.what_retained
            sess.commit()
            log.info("deletion trader=%s outcome=deleted", trader_id)
        except SQLAlchemyError:
            # One transaction, so a failure anywhere, the commit included, leaves every
            # row; and his file goes only after the commit. He is told nothing went.
            sess.rollback()
            log.exception("delete everything failed and was rolled back")
            log.info("deletion trader=%s outcome=rolled_back", trader_id)
            return page(
                request,
                "delete_confirm.html",
                status_code=503,
                title="Delete everything",
                error=NOTHING_DELETED,
            )

    # hide_nav: the header would otherwise offer "Your account" and "Sign out"
    # for an account that no longer exists, because the cookie is still on the
    # request that renders this page.
    response = page(
        request,
        "delete_done.html",
        title="Deleted",
        removed=removed,
        retained=retained,
        hide_nav=True,
    )
    # His session is for an account that no longer exists. Clearing the cookie is
    # tidiness, not security: current_trader checks a session against its account.
    response.delete_cookie(auth.SESSION_COOKIE)
    return response
