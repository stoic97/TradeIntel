"""Passwords, sessions and CSRF.

Three decisions worth stating, because each is a place auth layers leak:

**argon2id, never the password.** The hash is the only form stored. A reset is a new
hash set by an admin command, not a recovered password, because no recoverable form
exists.

**Sessions are signed cookies, not rows.** A signed cookie needs no table and no
cleanup, and the signature makes forgery as hard as the secret key. The cost is that
a session cannot be revoked server-side for all devices; with few
accounts and a password reset available that is an acceptable v1 trade, and it is
recorded here rather than discovered later.

**CSRF tokens are signed and bound to the session.** A token from one session cannot
be posted in another, so a form stolen from a page the attacker rendered is useless.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from itsdangerous import BadSignature, URLSafeSerializer

MIN_PASSWORD_LENGTH = 12
SESSION_COOKIE = "scope_session"
CSRF_SALT = "scope-csrf"
SESSION_SALT = "scope-session"

_hasher = PasswordHasher()


class PasswordTooShort(Exception):
    """Raised with the length in the message, so the page can say it plainly."""


@dataclass(frozen=True)
class Session:
    trader_id: int
    csrf_secret: str
    account: str = ""  # account_mark of the account it was issued for


def login_id_as_stored(typed: str) -> str:
    """A login id as sign-up stores it and sign-in looks it up: the one reading for both.

    The spaces around it go, since a phone keyboard adds one after a suggested word. Its
    case stays: sign-up has always kept the case he chose, so folding it here would make
    two stored ids answer to one.
    """
    return typed.strip()


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordTooShort(f"A password needs at least {MIN_PASSWORD_LENGTH} characters.")
    return _hasher.hash(password)


NO_PASSWORD = "!no-password:"
"""How a stored hash says the account has no password (it signs in with Google).
No argon2 hash starts with "!", so no password can ever verify against it."""


def no_password() -> str:
    """The stored hash of an account that has no password: unusable, and unique to the account,
    because account_mark is made from it and two accounts must never share a mark."""
    return NO_PASSWORD + secrets.token_urlsafe(32)


def has_password(stored_hash: str) -> bool:
    return not stored_hash.startswith(NO_PASSWORD)


def verify_password(stored_hash: str, password: str) -> bool:
    if not has_password(stored_hash):
        return False
    try:
        return _hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def account_mark(password_hash: str, secret_key: str) -> str:
    """What ties a session to one account rather than to its number.

    A trader id can be used again once its account has gone. The salted hash is unique to
    the account and changes with its password, so a reset ends older sessions too. A signed
    cookie can be read by whoever holds it, so it carries this, never the hash.
    """
    return hmac.new(secret_key.encode(), password_hash.encode(), hashlib.sha256).hexdigest()


def new_session(trader_id: int, password_hash: str, secret_key: str) -> Session:
    return Session(
        trader_id=trader_id,
        csrf_secret=secrets.token_urlsafe(16),
        account=account_mark(password_hash, secret_key),
    )


def session_is_for(session: Session, password_hash: str, secret_key: str) -> bool:
    return secrets.compare_digest(session.account, account_mark(password_hash, secret_key))


def seal_session(session: Session, secret_key: str) -> str:
    serializer = URLSafeSerializer(secret_key, salt=SESSION_SALT)
    return serializer.dumps(
        {"t": session.trader_id, "c": session.csrf_secret, "a": session.account}
    )


def open_session(raw: str | None, secret_key: str) -> Session | None:
    if not raw:
        return None
    serializer = URLSafeSerializer(secret_key, salt=SESSION_SALT)
    try:
        data = serializer.loads(raw)
    except BadSignature:
        return None
    # A cookie from before the mark has none, matches no account, and signs in again.
    return Session(
        trader_id=int(data["t"]), csrf_secret=str(data["c"]), account=str(data.get("a", ""))
    )


def csrf_token(session: Session | None, secret_key: str) -> str:
    """A token bound to this session, or to the anonymous one before login."""
    serializer = URLSafeSerializer(secret_key, salt=CSRF_SALT)
    return serializer.dumps(session.csrf_secret if session else "anonymous")


def csrf_ok(token: str | None, session: Session | None, secret_key: str) -> bool:
    if not token:
        return False
    serializer = URLSafeSerializer(secret_key, salt=CSRF_SALT)
    try:
        bound_to = serializer.loads(token)
    except BadSignature:
        return False
    expected = session.csrf_secret if session else "anonymous"
    return secrets.compare_digest(str(bound_to), expected)
