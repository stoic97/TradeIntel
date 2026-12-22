"""Configuration, read from the environment. No secret has a default.

A default secret key is the kind of thing that works perfectly in development and
signs every session on the server with a value that is in the repository. There is
no default: a missing SCOPE_SECRET_KEY stops the app from starting, loudly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    file_store: Path
    secret_key: str
    file_key: str
    production: bool
    admin_login_ids: frozenset[str] = frozenset()
    """Who may see /admin. Empty or unset means nobody: it fails closed, and the app starts."""
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    """Continue with Google: the OAuth client made on the company's Google account.
    Both unset, or either, means Google sign-in is off: no button, and /auth/google/* is a 404.
    The secret lives in /etc/scope/scope.env on the server and in the password manager, never in
    git, and is left out of this object's repr so a logged settings line can't carry it."""

    resend_api_key: str = field(default="", repr=False)
    """Password reset by email: Resend's API key, sending only and for plusev.in only. Unset
    means mail is off: no recovery email, no reset link, and /password/* is a 404. It lives in
    /etc/scope/scope.env on the server, never in git, and is left out of this object's repr."""

    public_url: str = ""
    """This Scope's own address as a trader types it, https://scope.plusev.in on production and
    https://staging.scope.plusev.in on staging, with no trailing slash. Every link in an email is
    built on it, never on the Host a request named: a link built from the Host would let anyone
    who reaches the app with a Host of their own have a trader mailed a genuine reset link that
    points at them. Required whenever mail is on, so from_env refuses the key without it."""

    @property
    def google_on(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def mail_on(self) -> bool:
        return bool(self.resend_api_key and self.public_url)

    @classmethod
    def from_env(cls) -> Settings:
        secret = os.environ.get("SCOPE_SECRET_KEY")
        if not secret:
            raise RuntimeError(
                "SCOPE_SECRET_KEY is not set. It signs session cookies, so there is no "
                "default: a default would mean every deployment shares a key that is "
                "in the repository."
            )
        file_key = os.environ.get("SCOPE_FILE_KEY")
        if not file_key:
            raise RuntimeError(
                "SCOPE_FILE_KEY is not set. It encrypts raw tradebooks at rest, so "
                "there is no default: a defaulted key looks like protection and is "
                "not. Generate one with "
                "`python -c 'from services.production.accounts.file_store import "
                "generate_key; print(generate_key())'`, keep it in /etc/scope/ and "
                "in a password manager, and exclude it from backups."
            )
        resend_api_key = os.environ.get("SCOPE_RESEND_API_KEY", "").strip()
        public_url = os.environ.get("SCOPE_PUBLIC_URL", "").strip().rstrip("/")
        if resend_api_key and not public_url.startswith(("https://", "http://")):
            raise RuntimeError(
                "SCOPE_RESEND_API_KEY is set but SCOPE_PUBLIC_URL is not a full address "
                "(https://scope.plusev.in on production). Every link in a reset or confirming "
                "email is built on it, never on the request's Host, so mail can't run without it."
            )
        return cls(
            database_url=os.environ.get("SCOPE_DB", "sqlite:///scope.db"),
            file_store=Path(os.environ.get("SCOPE_FILES", "./_files")),
            secret_key=secret,
            file_key=file_key,
            production=os.environ.get("SCOPE_PRODUCTION", "").lower() in ("1", "true", "yes"),
            admin_login_ids=frozenset(
                login_id.strip()
                for login_id in os.environ.get("ADMIN_LOGIN_IDS", "").split(",")
                if login_id.strip()
            ),
            google_client_id=os.environ.get("SCOPE_GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=os.environ.get("SCOPE_GOOGLE_CLIENT_SECRET", "").strip(),
            resend_api_key=resend_api_key,
            public_url=public_url,
        )
