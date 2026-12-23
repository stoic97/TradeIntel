"""Email Scope sends: a recovery email's confirming link, a password reset link, and the opt-in
"Your day is in" email (notify/day_in.py).

Sent through Resend's API from no-reply@plusev.in, with replies going to team@plusev.in, whose
mailbox stays on Zoho. Zoho Mail's free plan can't send from an app (its admin console shows SMTP,
forwarding and routing as paid only, 22 Dec 2026); Resend's free plan sends 100 a day.

Plain text, no tracking, no images: nothing in the email reports back that it was opened. The key
is the server's (``Settings.resend_api_key``); nothing here keeps it, logs it or puts it in what
is raised. The standard library's HTTP, as the broker clients use, so no library is added for one
request.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable

SEND_URL = "https://api.resend.com/emails"
FROM = "Scope by PlusEV <no-reply@plusev.in>"
REPLY_TO = "team@plusev.in"
TIMEOUT_SECONDS = 10.0

Transport = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]


class NotSent(Exception):
    """Resend didn't take the email. The message is for the log; it never carries the key."""


def urllib_transport(method, url, headers, body, timeout):
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as answered:
        return answered.code, answered.read()


def send(
    api_key: str,
    to: str,
    subject: str,
    text: str,
    transport: Transport | None = None,
    headers: dict[str, str] | None = None,
) -> None:
    """``headers`` are the email's own (the day-in email's List-Unsubscribe), not the request's."""
    email: dict[str, object] = {
        "from": FROM,
        "to": [to],
        "reply_to": REPLY_TO,
        "subject": subject,
        "text": text,
    }
    if headers:
        email["headers"] = dict(headers)
    body = json.dumps(email).encode()
    request_headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    try:
        status, _ = (transport or urllib_transport)(
            "POST", SEND_URL, request_headers, body, TIMEOUT_SECONDS
        )
    except Exception:  # noqa: BLE001 - any failure to reach Resend is the same answer
        raise NotSent("Resend could not be reached") from None
    if not 200 <= status < 300:
        raise NotSent(f"Resend answered {status}")
