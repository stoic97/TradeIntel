"""Connect Groww: paste a token, see the connection, connect again, disconnect.

The connect is Groww's access token, from his API keys page, pasted with his Groww account ID
(his UCC), as the founder ruled on 18 Dec on the broker-connect epic. Groww's trading API needs
Groww's paid plan and gives the day's orders only, so the tab says the first before he connects,
and step 3 asks once for his order history for the days before (``ConnectGuide.today_only``).

The tab is the one Connect frame (``connect_tab``, ``connect/broker.html``), drawn from Groww's
entry in ``connect_guides``. Pressing "Connect Groww" is his agreement (the founder's ruling of 20
Dec 2026 on the epic): there is no tick, and the grant is recorded once for Groww.

What a connect does, in order: a real account is refused while the broker consent is an
unreviewed draft (before anything is sent to Groww); the account ID is checked by the registry's
rule; the same account already connected is said so and left as it is; Groww's profile call is
asked whether the token works and whose it is, and the UCC it names must be the account ID he
typed; and only then is his agreement recorded and the token kept, encrypted, through
``broker_connection.store_key``, until 06:00 IST, when Groww ends it, in one commit. Then step 3,
the Syncing page (``connect_sync``), runs the first fetch while he watches.

The token is a credential he copies from Groww, not an answer about his trading, so it is a pasted
field; every answer Scope asks of him stays a tap. It is never written back into a page, never
logged, and never in an error. Disconnect removes his Groww connection only: another broker's
connection, and his agreement for it, stay.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from services.production.accounts import broker_connection as bc
from services.production.accounts import groww_client as gc
from services.production.api import connect_guides, connect_sync, connect_tab
from services.production.api import groww_fetch as gw
from services.production.api.routes_identity import require_csrf
from services.production.db import models as m
from services.production.db.session import make_session

router = APIRouter()

BROKER = gw.BROKER
MAX_TOKEN = 8 * 1024  # a Groww token is a few hundred characters; anything far longer is not one

NOT_OPEN = "Connecting Groww isn't open yet. Upload your order history in the meantime."
NO_TOKEN = "Paste your Groww access token."
OTHER_ACCOUNT = "That token belongs to a different Groww account from this client code."
REJECTED = "Groww did not accept that token. Make a new one on Groww and paste it here."
UNREACHABLE = "We couldn't reach Groww just now, so nothing was kept. Try again in a minute."
DISCONNECTED = (
    "Disconnected. Scope deleted its copy of your Groww key and will fetch nothing more. "
    "Your record and reports stay as they are."
)
PAID = (
    "Groww's trading API needs Groww's paid Trading API plan. Without it, Groww won't make a token."
)
FOOTER = (
    "Scope only reads your trades. It never places, changes or cancels an order. Groww's token "
    "ends at 6am each day; then you paste a fresh one here."
)
CONNECTED_LINE = "Scope fetches your new trades each time you open it."
AGAIN_HOW = "Make a new token on Groww and paste it here."
AGAIN = "When your broker's key expires, we delete our copy and ask you to connect again."
"""Consent version 3's sentence (signed on the consent ticket), said as he connects again."""


def _render(
    request: Request,
    sess,
    trader: m.Trader,
    *,
    status_code: int = 200,
    again: bool = False,
    **extra,
):
    return connect_tab.render(
        request,
        sess,
        trader,
        BROKER,
        status_code=status_code,
        again=again,
        lead=f"{AGAIN} {AGAIN_HOW}" if again else PAID,
        note=FOOTER,
        connected_line=CONNECTED_LINE,
        not_open=NOT_OPEN,
        **extra,
    )


@router.get("/connect/groww", response_class=HTMLResponse)
def connect_page(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        return _render(request, sess, trader, again=request.query_params.get("again") == "1")


@router.post("/connect/groww", response_class=HTMLResponse)
def connect(
    request: Request,
    csrf_token: str = Form(None),
    client_id: str = Form(""),
    token: str = Form(""),
    again: str = Form(""),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None

        def refuse(sentence: str, status_code: int = 400):
            error = connect_guides.refusal(BROKER, sentence)
            return _render(
                request, sess, trader, status_code=status_code, error=error, again=again == "1"
            )

        agreeing = connect_tab.agreeing(sess, trader, BROKER)
        if agreeing and not connect_tab.open_to(trader):
            return refuse(NOT_OPEN, status_code=403)
        try:  # the registry's check, before anything is sent to Groww
            client_id = connect_guides.check_client_id(BROKER, client_id)
        except connect_guides.ClientIdRefused as why:
            return refuse(why.sentence)
        live = bc.live_account(sess, trader, BROKER)
        if live is not None and live.upper() == client_id.upper():
            return refuse(connect_guides.already_connected(BROKER, live), status_code=409)
        token = token.strip()
        if not token or len(token) > MAX_TOKEN:
            return refuse(NO_TOKEN)
        transport = getattr(request.app.state, "groww_transport", None)
        try:
            profile = gc.GrowwClient(token, transport=transport).profile()
        except gc.TokenRejected:
            return refuse(REJECTED)
        except gc.GrowwError:
            return refuse(UNREACHABLE, status_code=503)
        answered = str(profile.get("ucc") or "")
        if answered.upper() != client_id.upper():
            return refuse(OTHER_ACCOUNT)
        if agreeing:
            bc.grant(sess, trader)  # his press of Connect, recorded on the version in force
        bc.store_key(
            sess,
            trader,
            BROKER,
            token,
            request.app.state.settings.file_key,
            expires_at=gc.expires_at(datetime.now(UTC)),
            account=answered,
        )
        sess.commit()
        # Step 3: the Syncing page runs the first fetch and says what it brought.
        return connect_sync.signed_in(request, trader, BROKER)


@router.post("/connect/groww/disconnect", response_class=HTMLResponse)
def disconnect(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    with make_session(request.app.state.engine) as sess:
        trader, away = connect_tab.gate(request, sess)
        if away is not None:
            return away
        assert trader is not None
        # Groww only: its token goes, and the withdrawal is for Groww alone; another broker's
        # connection and his agreement for it stay.
        bc.disconnect(sess, trader, BROKER)
        sess.commit()
        return _render(request, sess, trader, notice=DISCONNECTED)
