"""The form token for a client's session, computed the way the app computes it [TICKET-1124].

Every page renders auth.csrf_token(current session, secret key), and the token is bound to the
session, not to the form: fetching a page only to read it back costs a full render for a value
already known here. One test per form still reads it off the rendered page, and
tests/unit/test_faster_requests.py pins that the two agree.
"""

from __future__ import annotations

from services.production.accounts import auth


def token_for(client) -> str:
    """The token the client's next page would carry: its session's, or the anonymous one."""
    key = client.app.state.settings.secret_key
    session = auth.open_session(client.cookies.get(auth.SESSION_COOKIE), key)
    return auth.csrf_token(session, key)
