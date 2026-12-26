"""Renewing the day's Fyers login on the server, so an admin signs in about twice a month.

Fyers' sign-in answers with a refresh token beside the day's token. It lasts about 15 days, and
with it and the account's PIN Fyers gives a new day's token with nobody signing in. Both are kept
the way a broker key is kept:

* only as Fernet ciphertext under the file key (``SCOPE_FILE_KEY``, the cipher broker keys and the
  day's token use), in one row;
* the PIN is typed by an admin on the admin page, never put in an env file;
* ``read`` is the one place either is decrypted, for the sync's renewal;
* neither goes into a log, a page, an error or the admin trail. Nothing here logs.

A new sign-in replaces the refresh token and deletes the PIN, so the PIN is always typed after
the sign-in it goes with. "Connect Fyers" again or a disconnect deletes the row at once.

A renewal the broker refuses deletes the PIN, so a wrong PIN is never sent twice and the timer
can't lock the account; one it can't reach keeps the PIN for the next run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from services.production.db import models as m
from services.production.market import fyers
from services.production.market import token as market_token

ZONE = ZoneInfo("Asia/Kolkata")
LASTS = timedelta(days=15)
"""Fyers' word for a refresh token's life, used when the token carries no ``exp`` of its own."""
WARN_DAYS = 3
RENEWED_BY = "server:refresh-token"
PIN_SHAPE = re.compile(r"\d{4,6}")


@dataclass(frozen=True, repr=False)
class Kept:
    refresh_token: str
    pin: str | None

    def __repr__(self) -> str:
        return "Kept(<hidden>)"


def _row(sess: Session) -> m.MarketRenewal | None:
    return sess.scalars(select(m.MarketRenewal)).first()


def _seal(file_key: str, value: str) -> str:
    return Fernet(file_key.encode()).encrypt(value.encode()).decode()


def _open(file_key: str, ciphertext: str | None) -> str | None:
    if ciphertext is None:
        return None
    try:
        return Fernet(file_key.encode()).decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def keep_refresh(
    sess: Session, file_key: str, refresh_token: str, *, actor: str, now: datetime
) -> datetime:
    """Keep a sign-in's refresh token in the one row, deleting any PIN; returns when it ends."""
    ends = market_token.jwt_expiry(refresh_token) or now + LASTS
    ciphertext = _seal(file_key, refresh_token)
    row = _row(sess)
    if row is None:
        sess.add(
            m.MarketRenewal(
                refresh_ciphertext=ciphertext,
                refresh_expires_at=ends,
                pin_ciphertext=None,
                kept_at=now,
                kept_by=actor,
            )
        )
    else:
        row.refresh_ciphertext, row.refresh_expires_at = ciphertext, ends
        row.pin_ciphertext, row.kept_at, row.kept_by = None, now, actor
    sess.flush()
    return ends


def keep_pin(sess: Session, file_key: str, pin: str, *, now: datetime) -> bool:
    """Keep the PIN beside the refresh token. False when no refresh token is kept; ValueError
    (which never repeats what was typed) when it isn't four to six digits."""
    pin = (pin or "").strip()
    if not PIN_SHAPE.fullmatch(pin):
        raise ValueError("the PIN is four to six digits")
    row = _row(sess)
    if row is None:
        return False
    row.pin_ciphertext, row.kept_at = _seal(file_key, pin), now
    sess.flush()
    return True


def forget(sess: Session) -> None:
    """Delete the refresh token and the PIN at once. Caller commits."""
    sess.execute(delete(m.MarketRenewal))
    sess.flush()


def read(sess: Session, file_key: str, *, now: datetime) -> Kept | None:
    """The refresh token and the PIN, for the renewal only: None when none is kept or the key
    can't open it. An ended refresh token is still handed back; ``renew`` won't send it."""
    row = _row(sess)
    if row is None:
        return None
    refresh = _open(file_key, row.refresh_ciphertext)
    if refresh is None:
        return None
    return Kept(refresh, _open(file_key, row.pin_ciphertext))


def ends(sess: Session) -> datetime | None:
    row = _row(sess)
    return row.refresh_expires_at if row else None


def renew(
    sess: Session, app: fyers.FyersApp, file_key: str, *, now: datetime, transport=None
) -> tuple[str | None, str | None]:
    """A new day's token from what is kept, saved encrypted; or None and one line saying why,
    with no secret in it. Nothing kept is (None, None): the sync says "needs login" as before.
    Caller commits."""
    row = _row(sess)
    kept = read(sess, file_key, now=now)
    if row is None or kept is None:
        return None, None
    if row.refresh_expires_at <= now:
        day = row.refresh_expires_at.astimezone(ZONE)
        return None, f"the refresh token ended on {day:%d %b %Y}; connect Fyers again"
    if kept.pin is None:
        return None, "no PIN is kept; type it on the admin page"
    try:
        login = fyers.renew(app, kept.refresh_token, kept.pin, transport=transport)
    except fyers.RenewalRefused as refused:
        row.pin_ciphertext = None
        sess.flush()
        return None, f"{refused}; the PIN is deleted, type it again on the admin page"
    except fyers.RenewalUnreachable as unreachable:
        return None, f"{unreachable}; the next run tries again"
    try:
        market_token.save(sess, file_key, login.access_token, actor=RENEWED_BY, now=now)
    except ValueError:
        return None, "the broker's answer is not a token with an expiry"
    if login.refresh_token:
        row.refresh_ciphertext = _seal(file_key, login.refresh_token)
        row.refresh_expires_at = market_token.jwt_expiry(login.refresh_token) or now + LASTS
    sess.flush()
    return login.access_token, None


def _day(at: datetime) -> str:
    return at.astimezone(ZONE).strftime("%d %b %Y")


def card_line(refresh_ends: datetime | None, pin_kept: bool, *, now: datetime) -> str:
    """What the card says about renewing, from the refresh token's end and whether a PIN is kept."""
    if refresh_ends is None:
        return "none kept; the next sign-in keeps one"
    left = (refresh_ends.astimezone(ZONE).date() - now.astimezone(ZONE).date()).days
    if refresh_ends <= now:
        return f"ended on {_day(refresh_ends)}. Connect Fyers again."
    if left <= WARN_DAYS:
        return f"ends on {_day(refresh_ends)}. Connect Fyers again before then."
    if not pin_kept:
        return (
            f"ends on {_day(refresh_ends)}. Type the account's PIN below and the server renews "
            "the day's login from it each morning."
        )
    return f"ends on {_day(refresh_ends)}. The server renews the day's login from it each morning."
