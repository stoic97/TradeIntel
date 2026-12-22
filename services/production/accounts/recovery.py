"""Password reset by email: the two links Scope mails and the words of the two emails.

**The reset link dies when the password changes.** Its token is signed and carries the account's
mark (``auth.account_mark``), which is made from the stored password hash. Setting a new password
changes the hash, so the same link no longer matches: it works once, with nothing stored. It also
lasts one hour at most. Sessions carry the same mark, so the reset signs out every session from
before it.

**A recovery email counts only once he has opened its link.** The confirming token carries the
account and the email it was sent to; opening it marks that email confirmed, if it is still the
account's email. A reset link goes only to a confirmed email.

Both tokens are signed with the server's secret key, each with its own salt, so one can never be
used as the other.
"""

from __future__ import annotations

import re
import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from services.production.accounts import auth

RESET_SALT = "scope-password-reset"
CONFIRM_SALT = "scope-recovery-email-confirm"
RESET_SECONDS = 60 * 60
CONFIRM_SECONDS = 24 * 60 * 60

RESET_PATH = "/password/reset"
CONFIRM_PATH = "/account/recovery-email/confirm"

EMAIL_MAX = 320
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def looks_like_an_email(typed: str) -> bool:
    return len(typed) <= EMAIL_MAX and _EMAIL.match(typed) is not None


def as_stored(typed: str) -> str:
    """An email as it is kept and looked up: no spaces around it, lower case."""
    return typed.strip().lower()


def reset_token(trader_id: int, password_hash: str, secret_key: str) -> str:
    mark = auth.account_mark(password_hash, secret_key)
    return URLSafeTimedSerializer(secret_key, salt=RESET_SALT).dumps({"t": trader_id, "a": mark})


def reset_for(token: str, secret_key: str) -> tuple[int, str] | None:
    """The account a reset link is for, and the mark it must still have; None if it is no good."""
    try:
        data = URLSafeTimedSerializer(secret_key, salt=RESET_SALT).loads(
            token, max_age=RESET_SECONDS
        )
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("t"), int) or not data.get("a"):
        return None
    return data["t"], str(data["a"])


def still_for(mark: str, password_hash: str, secret_key: str) -> bool:
    """Whether the account's password is still the one the link was made for."""
    return secrets.compare_digest(mark, auth.account_mark(password_hash, secret_key))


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


def reset_text(login_id: str, link: str) -> str:
    return (
        f"Someone asked to reset the password of the Scope account {login_id}.\n\n"
        f"To choose a new password, open this link. It works once, for one hour:\n{link}\n\n"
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
