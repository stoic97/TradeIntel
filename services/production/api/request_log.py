"""What the app writes to its log (TICKET-938): one format, one line per request, no private word.

The output goes to stderr, which systemd sends to journald (``journalctl -u scope``). That is
the droplet's own journal, not an outside service; the data-flow map lists it.

A line says *what happened*, never *to whom* beyond the trader's number. Never logged, here or
in any line this module's callers write: a request body, a query string, a login id, a password,
a file name, a file's contents, a rupee figure. The trader is his id, read from the signed
session cookie, so a visitor is ``-``.
"""

from __future__ import annotations

import logging
import logging.config
import os
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.production.accounts import auth, google_sign_in, recovery

ACCESS = "uvicorn.access"
LEVEL_VARIABLE = "SCOPE_LOG_LEVEL"
ROOT = "services.production"
REQUESTS = f"{ROOT}.request"
FORMAT = "%(levelname)s %(name)s: %(message)s"  # journald adds the time and the unit

_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


def level_from_env() -> str:
    """INFO unless SCOPE_LOG_LEVEL names a level; a misspelling must not silence the log."""
    wanted = os.environ.get(LEVEL_VARIABLE, "").strip().upper()
    return wanted if wanted in _LEVELS else "INFO"


def configure_logging() -> None:
    """Every module under ``services.production`` writes through one handler and one format.

    Only that namespace is configured, and its records still reach the root logger, so uvicorn's
    own loggers and a test's capture are left as they were. uvicorn's access logger gets one
    filter, added once, that drops the query string of a path that can carry a token.
    """
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"scope": {"format": FORMAT}},
            "handlers": {
                "stderr": {
                    "class": "logging.StreamHandler",
                    "formatter": "scope",
                    "stream": "ext://sys.stderr",
                }
            },
            "loggers": {ROOT: {"handlers": ["stderr"], "level": level_from_env()}},
        }
    )
    access = logging.getLogger(ACCESS)
    if not any(isinstance(each, DropSecretQueries) for each in access.filters):
        access.addFilter(DropSecretQueries())


SECRET_QUERY_PATHS = recovery.SECRET_QUERY_PATHS | {google_sign_in.CALLBACK_PATH}
"""The reset and confirm links' paths, and Google's way back, whose code and state are in its
query string."""


class DropSecretQueries(logging.Filter):
    """uvicorn's access line without the query string of a path that can carry a token
    (``SECRET_QUERY_PATHS``); every other line as uvicorn wrote it.

    uvicorn logs ``'%s - "%s %s HTTP/%s" %d'`` with the path and its query as the third
    argument. The filter sits on uvicorn's own logger, so it holds whatever handler uvicorn's
    log config gives it.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path, mark, _query = args[2].partition("?")
            if mark and path in SECRET_QUERY_PATHS:
                record.args = (args[0], args[1], path, args[3], args[4])
        return True


def trader_of(scope: Scope, secret_key: str) -> str:
    """The trader's id from the signed cookie, or ``-``. Never his login id."""
    for name, value in scope.get("headers", ()):
        if name == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, raw = part.strip().partition("=")
                if key == auth.SESSION_COOKIE:
                    opened = auth.open_session(raw, secret_key)
                    return str(opened.trader_id) if opened is not None else "-"
    return "-"


class RequestLog:
    """One line per request, written when it ends; an unhandled exception adds its stack trace.

    The exception goes on to the error response it always had (the server's plain 500): this
    only writes it down first.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.log = logging.getLogger(REQUESTS)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def noting(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, noting)
        except Exception:
            self.log.exception("unhandled exception")
            raise
        finally:
            app = scope["app"]
            self.log.info(
                "method=%s path=%s status=%s ms=%d trader=%s version=%s",
                scope["method"],
                scope["path"],
                status,
                (time.perf_counter() - started) * 1000,
                trader_of(scope, app.state.settings.secret_key),
                app.state.code_version,
            )
