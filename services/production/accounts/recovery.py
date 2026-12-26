"""Password reset by email: the two links Scope mails and the words of the two emails.

**The reset link is random, kept only as a hash, and works once.** Its token is 32 random bytes
that say nothing about the account. Scope keeps only the token's SHA-256
(``models.PasswordResetToken``), so a copy of the database can't be turned into a working link.
A link lasts ``RESET_SECONDS`` (30 minutes) from when it was made; using it deletes it, a newer
link replaces it, and changing or removing the recovery email ends it. Setting the password also
changes the account's mark, so the reset signs out every session from before it.

**A recovery email counts only once he has opened its link.** The confirming token carries the
account and the email it was sent to; opening it marks that email confirmed, if it is still the
account's email. A reset link goes only to a confirmed email.

The confirming token is signed with the server's secret key and its own salt.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

CONFIRM_SALT = "scope-recovery-email-confirm"
RESET_SECONDS = 30 * 60
CONFIRM_SECONDS = 24 * 60 * 60

RESET_PATH = "/password/reset"
OPEN_PATH = "/password/reset/open"
CONFIRM_PATH = "/account/recovery-email/confirm"

SECRET_QUERY_PATHS = frozenset({RESET_PATH, OPEN_PATH, CONFIRM_PATH})
"""Paths whose query string can carry a token: an access line names them without it."""

EMAIL_MAX = 320
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def looks_like_an_email(typed: str) -> bool:
    return len(typed) <= EMAIL_MAX and _EMAIL.match(typed) is not None


def as_stored(typed: str) -> str:
    """An email as it is kept and looked up: no spaces around it, lower case."""
    return typed.strip().lower()


def new_reset_token() -> tuple[str, str]:
    """A fresh reset token for the link, and the hash that is all Scope keeps of it."""
    token = secrets.token_urlsafe(32)
    return token, reset_token_hash(token)


def reset_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset_still_open(created_at: datetime, now: datetime) -> bool:
    """Whether a link made at ``created_at`` is younger than RESET_SECONDS."""
    return now - created_at < timedelta(seconds=RESET_SECONDS)


def confirm_token(trader_id: int, email: str, secret_key: str) -> str:
    return URLSafeTimedSerializer(secret_key, salt=CONFIRM_SALT).dumps({"t": trader_id, "e": email})


def confirm_for(token: str, secret_key: str) -> tuple[int, str] | None:
    try:
        data = URLSafeTimedSerializer(secret_key, salt=CONFIRM_SALT).loads(
            token, max_age=CONFIRM_SECONDS
        )
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("t"), int) or not data.get("e"):
        return None
    return data["t"], str(data["e"])


RESET_SUBJECT = "Reset your Scope password"
CONFIRM_SUBJECT = "Confirm your recovery email for Scope"


def reset_link(base: str, token: str) -> str:
    """The mailed link. The token sits after ``#``, which a browser keeps to itself: it never
    reaches Caddy or uvicorn, so no access log can hold it. The page's script posts it."""
    return f"{base}{RESET_PATH}#t={token}"


def reset_text(login_id: str, link: str, token: str) -> str:
    return (
        f"Someone asked to reset the password of the Scope account {login_id}.\n\n"
        f"To choose a new password, open this link. It works once, for 30 minutes:\n{link}\n\n"
        f"If the page asks for a reset code, it is:\n{token}\n\n"
        "If you didn't ask, ignore this email: your password stays as it is.\n\n"
        "Scope by PlusEV"
    )


def confirm_text(login_id: str, link: str) -> str:
    return (
        f"This email was added to the Scope account {login_id} for password resets.\n\n"
        f"To confirm it is yours, open this link. It works for one day:\n{link}\n\n"
        "If you didn't add it, ignore this email: nothing will be sent to it again.\n\n"
        "Scope by PlusEV"
    )
