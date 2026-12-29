"""The Scope web app: one FastAPI process, server-rendered, nothing external.

Every asset is served from ``static/``. No CDN, no font service, no analytics, no
error reporting -- each of those would be a system that sees a trader's pages, and
PRD section 10 makes every such system a line in the data-flow map and a name in the
consent text. A test scans rendered HTML for absolute URLs so this stays true by
accident as well as by intent.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from services.production.accounts import google_sign_in
from services.production.api import (
    chance,
    connect_sync,
    dial,
    door,
    figure_opener,
    file_accept,
    findings,
    formatting,
    head_requests,
    limits,
    request_log,
    routes_admin,
    routes_all_brokers,
    routes_api,
    routes_broker_account,
    routes_budget,
    routes_challenge,
    routes_charges,
    routes_columns,
    routes_connect,
    routes_connect_dhan,
    routes_connect_fyers,
    routes_connect_groww,
    routes_connect_upstox,
    routes_connect_zerodha,
    routes_consent,
    routes_day_in,
    routes_deletion,
    routes_eligibility,
    routes_events,
    routes_factors,
    routes_google,
    routes_hero,
    routes_home,
    routes_identity,
    routes_journal,
    routes_journal_tab,
    routes_mirror,
    routes_numbers,
    routes_password,
    routes_process,
    routes_public,
    routes_replay,
    routes_reveal,
    routes_rules,
    routes_sample,
    routes_upload,
    routes_week,
    static_assets,
    version,
    wins_gap,
    your_accounts,
)
from services.production.api.settings import Settings
from services.production.ctr.profiles.registry import UnknownInstrument
from services.production.db.session import make_engine, run_migrations
from services.production.journal import constants as k
from services.production.mirror.loader import MisdeclaredQuantityUnit

HERE = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(HERE / "templates"))
formatting.register(TEMPLATES.env)  # rupees, tone, count, minutes: one place, every page
static_assets.register(TEMPLATES.env)  # stylesheet and script addresses, versioned by content
dial.register(TEMPLATES.env)  # scope_dial: the Scope dial, drawn on the server
wins_gap.register(TEMPLATES.env)  # the math page's gap bar and years
findings.register(TEMPLATES.env)  # a finding's two labels, read only from a Finding
chance.register(TEMPLATES.env)  # the chance line, read only from its band (TICKET-919)
door.register(TEMPLATES.env)  # the door's words, one place (TICKET-914)
figure_opener.register(TEMPLATES.env)  # each card's How it's worked opener
file_accept.register(TEMPLATES.env)  # what every file input offers to take, phones included
your_accounts.register(TEMPLATES.env)  # the consent's "your settings" links to Your brokers


def code_version() -> str:
    """The tag being run, else the short sha (TICKET-948). /health and the admin page show it."""
    return version.describe(HERE)


def _body_too_large(scope) -> HTMLResponse:
    return routes_consent.upload_page(Request(scope), status_code=413, error=limits.TOO_LARGE)


def create_app(settings: Settings | None = None) -> FastAPI:
    request_log.configure_logging()
    config = settings or Settings.from_env()
    app = FastAPI(title="Scope", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = config
    app.state.code_version = code_version()
    app.state.templates = TEMPLATES
    app.state.engine = make_engine(config.database_url)
    run_migrations(app.state.engine)
    app.state.signups = limits.HourlyCount(cap=k.SIGNUPS_PER_IP_PER_HOUR)
    app.state.login_ids = limits.HourlyCount(cap=k.LOGIN_FAILURES_PER_ID_PER_HOUR)
    app.state.login_connections = limits.HourlyCount(cap=k.LOGIN_FAILURES_PER_IP_PER_HOUR)
    app.state.reset_requests = limits.HourlyCount(cap=k.RESET_REQUESTS_PER_IP_PER_HOUR)
    app.state.reset_emails = limits.HourlyCount(cap=k.RESET_EMAILS_PER_ACCOUNT_PER_HOUR)
    app.add_middleware(head_requests.HeadAsGet)  # innermost: added first
    app.add_middleware(limits.BodyCap, refuse=_body_too_large)
    app.state.since_restart = limits.SinceRestart()
    app.state.google_keys = google_sign_in.GoogleKeys()
    app.state.started_at = datetime.now(UTC)
    app.add_middleware(limits.ErrorCount)
    app.add_middleware(request_log.RequestLog)  # outermost: it times and writes every request
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    app.include_router(figure_opener.router)  # Check it yourself: a figure's own rows
    app.include_router(routes_home.router)
    app.include_router(routes_identity.router)
    app.include_router(routes_google.router)
    app.include_router(routes_password.router)
    app.include_router(routes_day_in.router)
    app.include_router(routes_api.router)  # Scope API v1 and its keys
    app.include_router(routes_consent.router)
    app.include_router(routes_upload.router)
    app.include_router(routes_columns.router)
    app.include_router(routes_broker_account.router)
    app.include_router(routes_connect_dhan.router)
    app.include_router(routes_connect_zerodha.router)
    app.include_router(routes_connect_upstox.router)
    app.include_router(routes_connect_groww.router)
    app.include_router(routes_connect_fyers.router)
    app.include_router(connect_sync.router)
    app.include_router(routes_charges.router)
    app.include_router(routes_mirror.router)
    app.include_router(routes_all_brokers.router)
    app.include_router(routes_numbers.router)
    app.include_router(routes_hero.router)
    app.include_router(routes_process.router)
    app.include_router(routes_public.router)
    app.include_router(routes_sample.router)
    app.include_router(routes_reveal.router)
    app.include_router(routes_replay.router)
    app.include_router(routes_connect.router)
    app.include_router(routes_events.router)
    app.include_router(routes_budget.router)
    app.include_router(routes_journal_tab.router)  # /journals, the Journal tab
    app.include_router(routes_journal.router)
    app.include_router(routes_rules.router)
    app.include_router(routes_week.router)
    app.include_router(routes_challenge.router)
    app.include_router(routes_eligibility.router)
    app.include_router(routes_factors.router)
    app.include_router(routes_deletion.router)
    app.include_router(routes_admin.router)

    @app.get("/health")
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok", "code_version": app.state.code_version})

    @app.exception_handler(404)
    def not_found(request: Request, _exc: Exception) -> HTMLResponse:
        # Through page() so a signed-in trader on a dead address still has his way back
        # to Home (TICKET-860). demo=None: a missing page is drawn from no file.
        from services.production.api.routes_identity import page

        return page(request, "404.html", status_code=404, title="Not found", demo=None)

    @app.exception_handler(MisdeclaredQuantityUnit)
    @app.exception_handler(UnknownInstrument)
    def record_not_readable(request: Request, exc: Exception) -> HTMLResponse:
        """A record the loader cannot size or place is a page, not a bare 500.

        Our gap, not the trader's error: the page the Mirror shows, so every route that reads
        his record says the same thing. It speaks signed words, never the exception's text.
        """
        return routes_mirror.record_not_ready(request, exc)

    @app.exception_handler(405)
    async def method_not_allowed(request: Request, exc: StarletteHTTPException):
        """A 405 at /admin would say something is there, so there it is the same 404."""
        if routes_admin.is_admin_path(request.url.path):
            return not_found(request, exc)
        return await http_exception_handler(request, exc)

    return app
