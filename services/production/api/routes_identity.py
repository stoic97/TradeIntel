"""Sign-up, login, logout, account.

The deliberate choices here are about what the pages do *not* say:

A failed login gives one answer whether the login id is unknown or the password is
wrong. Distinguishing them tells an attacker which half to keep trying.

Sign-up is open: anyone can make an account, and a new account is signed in straight
away. Consent and eligibility are what stand between it and a record, and neither
moved. It has to say a login id is taken, which is the one thing a sign-up can't avoid
saying, so a login id is not a secret. The password is.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import object_session

from services.production.accounts import api_keys, auth
from services.production.api import door, limits, visits
from services.production.ctr.adapters import units
from services.production.ctr.intake import day_versions as dv
from services.production.ctr.intake import outcomes, persist
from services.production.ctr.intake import pipeline as pl
from services.production.db import models as m
from services.production.db.session import make_session
from services.production.mirror import loader
from services.production.notify import day_in

router = APIRouter()

SIGN_IN_FAILED = "That login id and password do not match an account."


def _templates(request: Request):
    return request.app.state.templates


def _settings(request: Request):
    return request.app.state.settings


def current_session(request: Request) -> auth.Session | None:
    raw = request.cookies.get(auth.SESSION_COOKIE)
    return auth.open_session(raw, _settings(request).secret_key)


def current_trader(request: Request, sess) -> m.Trader | None:
    session = current_session(request)
    if session is None:
        return None
    trader = sess.get(m.Trader, session.trader_id)
    if trader is None:
        return None
    # The id alone isn't enough: it can belong to a later account by now.
    if not auth.session_is_for(session, trader.password_hash, _settings(request).secret_key):
        return None
    return trader


def page(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
    """Render a page with its CSRF token and sign-in state already in context."""
    session = current_session(request)
    context.setdefault("title", "Scope")
    context["csrf_token"] = auth.csrf_token(session, _settings(request).secret_key)
    context["signed_in"] = session is not None
    context.setdefault("google_on", _settings(request).google_on)  # Continue with Google
    context.setdefault("mail_on", _settings(request).mail_on)  # password reset by email
    if getattr(request.state, "sample_trader_id", None) is not None:
        # /sample (routes_sample): the invented trader's page says so itself, and carries
        # nothing of the visitor's: no demo line, no offer to read a file again.
        context.update(sample=True, demo=None, stale_import_id=None, confirmed_line=None)
    if "demo" not in context:
        from services.production import demo

        context["demo"] = demo.LINE if _drawn_from_demo(request, session, context) else None
    context.setdefault("stale_import_id", _read_again_offer(request, session, context))
    if "confirmed_line" not in context:
        context["confirmed_line"] = _confirmed_line(request, session, context)
    if "calculated" not in context:  # the gross wording retires where charges were calculated
        context["calculated"] = _charges_calculated(request, context.get("imp"))
    if "charges_known" not in context:  # every page's gross wording follows this one question
        context["charges_known"], context["stated"] = _charges_known(request, context.get("imp"))
    # The report's year and book filter (report_filter), set where the record was loaded.
    context.setdefault("report_filter", getattr(request.state, "report_filter", None))
    # The pasted link's card (door.card): set by the signed-out routes that carry it.
    context.setdefault("link_card", getattr(request.state, "link_card", None))
    # The one public line, "{N} tradebooks read so far": worked out only where a page says it.
    from services.production.api import public_count

    context.setdefault("tradebooks_read", lambda: public_count.for_request(request))
    _with_account_chip(request, session, context)
    _with_dhan_ends(request, session, name, context)
    # The nav's own context: the days waiting on his Journal tab, read once, only when drawn.
    # Never on /sample (the trader there is invented) or the admin pages.
    from services.production.api import journal_due

    elsewhere = context.get("sample") or request.url.path.startswith("/admin")
    own = None if elsewhere else session
    context.setdefault(
        "journal_due", journal_due.for_request(request, own, _settings(request).secret_key)
    )
    # What the record's lines count (ctr.adapters.units), decided once by its reader. The page
    # is drawn with that unit current, so every count it prints says its noun (unit_noun), and
    # the layout says the unit's line once. Nothing rendered is rewritten afterwards.
    unit = context.get("record_unit") or _record_unit(request, session, name, context)
    context["record_unit"] = unit
    _with_missing(request, session, context, banner=not unit.single_trades)
    with units.counting(unit):
        return _templates(request).TemplateResponse(
            request=request, name=name, context=context, status_code=status_code
        )


COUNTING_PAGES = (
    "scope/",
    "home_signed_in.html",
    "numbers.html",
    "charges.html",
    "import_review.html",
    "calculating.html",
    "reveal.html",
    "factors.html",
    "eligibility.html",
    "journal",
    "rules.html",
    "rules_click.html",
    "budget",
    "challenge",
    "process.html",
    "week.html",
    "year.html",
)
"""The pages that count a record's lines, by template name (a prefix): the report, its facts,
days and trade lists, the numbers, the charges, the reading of a file, the Journals, and the
rules, budget and challenge pages where they count his record against a rule or a number, Your
process, Your week and his year. Each says the file's banner once where the unit isn't a trade
(the file banner). Upload, connect, consent and account
pages, and the screens where a rule or a number is set, describe files and settings, not
counts: a rule's own words ("At most 3 trades in a day") are his and print as written."""


def _unit_of(request: Request, imp) -> units.Unit:
    """The unit of the upload a page is about. A record's unit can depend on its rows
    (``outcomes.unit_of``), so an import whose session has closed is read again to decide it."""
    if not isinstance(imp, m.Import):
        return outcomes.unit_of(getattr(imp, "adapter_id", None))
    if object_session(imp) is not None:
        return outcomes.unit_of(imp)
    with make_session(request.app.state.engine) as sess:
        return outcomes.unit_of(sess.get(m.Import, imp.id))


def _record_unit(request: Request, session, name: str, context: dict) -> units.Unit:
    """The unit of the record a counting page is drawn from: the upload it is about, else the
    signed-in trader's record, else the record the request loaded (``loader.load_for``). Any
    other page, and the sample, count nothing of his."""
    if not name.startswith(COUNTING_PAGES) or context.get("sample"):
        return units.TRADE
    if context.get("imp") is not None:
        return _unit_of(request, context["imp"])
    if session is None:  # a page signed out (a shared challenge): the record it loaded
        return units.current()
    from services.production import demo

    with make_session(request.app.state.engine) as sess:
        trader = sess.get(m.Trader, session.trader_id)
        imp = demo.current_import(sess, trader) if trader is not None else None
        return outcomes.unit_of(imp)


def _with_missing(request: Request, session, context: dict, banner: bool) -> None:
    """On a record of contract-days, the file's banner in the unit line's place,
    by the record's reader (``scope_map.FILE_LINES``); and where a page names the fields its
    views lack (``missing_fields``), its one fix line per field the banner's link doesn't fill."""
    from services.production.api import scope_map as SM

    missing = context.get("missing_fields")
    if not banner and not missing:
        return
    adapter = _record_adapter(request, session, context)
    if banner and "file_line" not in context:
        context["file_line"] = SM.file_line(adapter)
    if missing:
        context["fix"] = SM.page_fix(missing, adapter, banner)


def _record_adapter(request: Request, session, context: dict) -> str | None:
    """The reader of the record a page is drawn from: the upload it is about, else the
    signed-in trader's own record."""
    imp = context.get("imp")
    if imp is None and session is not None:
        from services.production import demo

        with make_session(request.app.state.engine) as sess:
            trader = sess.get(m.Trader, session.trader_id)
            imp = demo.current_import(sess, trader) if trader is not None else None
            return getattr(imp, "adapter_id", None)
    return getattr(imp, "adapter_id", None)


def _with_account_chip(request: Request, session, context: dict) -> None:
    """Step 3's broker chip, on every signed-in page of his own: not on /sample, whose trader is
    invented, not on the admin pages, and not signed out. Also what a "Fetch now" came to, and
    what the first fetch after a connect brought (set by home)."""
    from services.production.api import broker_chip

    context.setdefault("chip", broker_chip)
    context.setdefault("connected_note", getattr(request.state, "connected_note", None))
    params = request.query_params
    context.setdefault("fetch_said", broker_chip.said(params.get("fetch"), params.get("broker")))
    path = request.url.path
    context.setdefault("chip_back", path)
    if "account_chip" in context:
        return
    if session is None or context.get("sample") or path.startswith("/admin"):
        context["account_chip"] = None
        return
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        context["account_chip"] = broker_chip.chip_for(sess, trader) if trader else None


def _with_dhan_ends(request: Request, session, name: str, context: dict) -> None:
    """The one line about his Dhan key's end (dhan_ends.for_page), on his own signed-in
    pages: not on /sample, the admin pages or signed out, and not on a Connect page, which is
    where the line leads."""
    if "dhan_ends" in context:
        return
    path = request.url.path
    if session is None or context.get("sample") or path.startswith(("/admin", "/connect")):
        context["dhan_ends"] = None
        return
    from services.production.api import dhan_ends

    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        context["dhan_ends"] = dhan_ends.for_page(sess, trader, name) if trader else None


def _charges_calculated(request: Request, imp) -> bool:
    """Whether the import a page is drawn from has charges we calculated."""
    # TICKET-1111
    if imp is None or getattr(imp, "id", None) is None:
        return False
    from services.production.charges import record as charge_record

    with make_session(request.app.state.engine) as sess:
        return charge_record.calculated(sess, imp)


def _charges_known(request: Request, imp) -> tuple[bool, bool]:
    """Whether the import a page is drawn from has its charges known, and whether they are his
    broker's own (charges.record.known and stated)."""
    if imp is None or getattr(imp, "id", None) is None:
        return bool(getattr(imp, "fees_available", False)), False
    from services.production.charges import record as charge_record

    with make_session(request.app.state.engine) as sess:
        return charge_record.known(sess, imp), charge_record.stated(sess, imp)


def _confirmed_line(request: Request, session, context: dict) -> str | None:
    """The line a page carries when the record it is drawn from was read from the columns the
    trader confirmed, not by a checked reader (``intake.confirmed``). Drawn from the same
    reading the demo line is: the page's own upload, or the record the report reads."""
    from services.production.ctr.intake import confirmed

    if "imp" in context:
        imp = context["imp"]
        if not confirmed.is_confirmed(getattr(imp, "adapter_id", None)):
            return None
    elif session is None:
        return None
    with make_session(request.app.state.engine) as sess:
        if "imp" not in context:
            # Most traders never confirm columns: one look at his own maps settles it, before
            # the record is looked for.
            if not confirmed.has_confirmed(sess, session.trader_id):
                return None
            trader = sess.get(m.Trader, session.trader_id)
            imp = loader.current_import(sess, trader) if trader else None
        return confirmed.line_for(sess, imp) if imp is not None else None


def _drawn_from_demo(request: Request, session, context: dict) -> bool:
    """Whether this page is drawn from the demo tradebook (TICKET-842), so it says so.

    A page about one upload says so by that upload; any other page of a signed-in
    trader, by the record the report reads. A refused real file is his, so its page
    does not, even while the demo is still his record.
    """
    from services.production import demo

    if "imp" in context:
        return demo.is_demo(context["imp"])
    if session is None:
        return False
    with make_session(request.app.state.engine) as sess:
        trader = sess.get(m.Trader, session.trader_id)
        return trader is not None and demo.is_demo(demo.current_import(sess, trader))


def _read_again_offer(request: Request, session, context: dict) -> int | None:
    """The import to offer a re-read of, on any page drawn from his current import.

    Asked of ``pipeline.read_again_due``, the one check the read-again route and the admin
    page ask too, never the deploy. Only the import the report reads can be read again, so a
    page about an older upload offers nothing. The page itself is never blocked.
    """
    imp = context.get("imp")
    if session is None or imp is None or not getattr(imp, "id", None):
        return None
    with make_session(request.app.state.engine) as sess:
        if not pl.read_again_due(sess, imp):
            return None
        trader = sess.get(m.Trader, session.trader_id)
        current = loader.current_import(sess, trader) if trader else None
    return imp.id if current is not None and current.id == imp.id else None


def require_csrf(request: Request, token: str | None) -> bool:
    return auth.csrf_ok(token, current_session(request), _settings(request).secret_key)


def _session_for(request: Request, trader: m.Trader) -> auth.Session:
    return auth.new_session(trader.id, trader.password_hash, _settings(request).secret_key)


def _set_session_cookie(response, request: Request, session: auth.Session) -> None:
    config = _settings(request)
    response.set_cookie(
        auth.SESSION_COOKIE,
        auth.seal_session(session, config.secret_key),
        httponly=True,
        samesite="lax",
        secure=config.production,
        max_age=60 * 60 * 24 * 30,
        path="/",
    )


def after_sign_in(request: Request, sess, trader: m.Trader) -> str:
    """Where a sign-in goes: the day Journal a "Your day is in" email was opening when it had to
    stop at sign-in, else where landing_for says he belongs."""
    return day_in.return_to(request.cookies.get(day_in.RETURN_COOKIE)) or landing_for(sess, trader)


def landing_for(sess, trader: m.Trader) -> str:
    """Where a trader belongs when he arrives.

    Not /account: a page telling him nothing has been uploaded is not a destination.
    With nothing yet, the upload page. With a record he has not yet been walked
    through - import check, guess, reveal, one number (handoff 5) - the import check
    of the upload his record comes from, which starts the walk: not simply his latest
    upload, which may be a file we refused and whose page has no way on. Once he has
    been through it, home. A guess, a number, or a report page he has opened says he has
    (TICKET-903: the number left the walk): in production
    the guess is skipped until its labels are frozen (TR-009), and the number is the
    walk's last step either way. A record that needs nothing from him (``record_is_clean``)
    goes straight home, never through the guess or the reveal. With uploads but
    no record, his latest, which says why.
    """

    def latest(*, with_trips: bool) -> m.Import | None:
        query = select(m.Import).where(m.Import.trader_id == trader.id)
        if with_trips:
            query = query.join(m.Trip, m.Trip.import_id == m.Import.id)
        return sess.scalars(query.order_by(m.Import.id.desc())).first()

    record = latest(with_trips=True)
    if record is None:
        refused = latest(with_trips=False)
        return f"/imports/{refused.id}" if refused is not None else "/connect"
    walked = any(
        sess.scalars(select(model.id).where(model.trader_id == trader.id)).first() is not None
        for model in (m.GuessAnswer, m.RiskBudgetDeclaration, m.DwellEvent)
    )
    return "/" if walked or record_is_clean(sess, record) else f"/imports/{record.id}"


def record_is_clean(sess, imp: m.Import) -> bool:
    """Whether an import needs nothing from him, so its import check can be skipped.

    No row set aside as unreadable, and no suspected duplicate he has yet to confirm. The one
    place that says it. Charges are not asked: a trade Scope's own rate table cannot price is
    Scope's gap, not something he can act on, and the pages say "before charges" for it.
    """
    from services.production.ctr.intake import persist

    unreadable = sess.scalars(
        select(m.ImportRow.id)
        .where(m.ImportRow.import_id == imp.id, m.ImportRow.status == "REJECTED")
        .limit(1)
    ).first()
    return unreadable is None and not persist.still_suspected(sess, imp)


LOGIN_ID_MAX = 100
SAMPLE_LOGIN_ID = "scope-sample"
"""Kept for /sample's record (routes_sample.LOGIN_ID), so no one can sign up as it."""
DISPLAY_NAME_MAX = 200


TAKEN = "That login id is taken."


def login_id_held(request: Request, sess, login_id: str) -> bool:
    """Whether a login id can't be had: someone holds it, or it is an admin's or the sample's.

    A listed id nobody holds, or one whose owner deleted himself, is still an admin's:
    registering it would make a stranger an admin. Sign-up and Google's login id step
    (routes_google) both ask this, so the two keep one rule.
    """
    taken = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).first()
    return (
        taken is not None
        or login_id in _settings(request).admin_login_ids
        or login_id == SAMPLE_LOGIN_ID
    )


def _signup_refused(request: Request, error: str):
    return page(
        request,
        "signup.html",
        status_code=400,
        title="Create your account",
        error=error,
    )


@router.get("/signup", response_class=HTMLResponse)
def signup_form(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is not None:
            return RedirectResponse(landing_for(sess, trader), status_code=303)
    return page(request, "signup.html", title="Create your account")


@router.post("/signup")
def signup(
    request: Request,
    login_id: str = Form(""),
    display_name: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    # Before the password is hashed: hashing is the costly part of a sign-up.
    connection = limits.connection(request)
    wait = request.app.state.signups.wait_seconds(connection)
    if wait:
        limits.count_refusal(request, limits.SIGNUP_CAP)
        return limits.with_retry_after(
            page(
                request,
                "signup.html",
                status_code=429,
                title="Create your account",
                error=limits.signups_refused(wait),
            ),
            wait,
        )

    # The door asks for a login id only, and calls him by it (TICKET-914).
    login_id = auth.login_id_as_stored(login_id)
    display_name = display_name.strip() or login_id
    if not login_id:
        return _signup_refused(request, "A login id is needed.")
    if len(login_id) > LOGIN_ID_MAX or len(display_name) > DISPLAY_NAME_MAX:
        return _signup_refused(request, "That name or login id is too long.")
    try:
        password_hash = auth.hash_password(password)
    except auth.PasswordTooShort as exc:
        return _signup_refused(request, str(exc))

    with make_session(request.app.state.engine) as sess:
        signed_in = current_trader(request, sess)
        if signed_in is not None:
            return RedirectResponse(landing_for(sess, signed_in), status_code=303)
        if login_id_held(request, sess, login_id):
            return _signup_refused(request, TAKEN)

        trader = m.Trader(
            display_name=display_name,
            login_id=login_id,
            password_hash=password_hash,
            created_at=datetime.now(UTC),
        )
        sess.add(trader)
        try:
            sess.flush()
        except IntegrityError:  # two people asked for one login id at once: the first has it
            sess.rollback()
            return _signup_refused(request, TAKEN)
        # No target: an admin action outlives a deletion, and a login id is his.
        sess.add(
            m.AdminAction(
                actor=f"trader:{trader.id}", action="sign_up", target=None, at=datetime.now(UTC)
            )
        )
        sess.commit()
        request.app.state.signups.add(connection)

        response = RedirectResponse(landing_for(sess, trader), status_code=303)
        _set_session_cookie(response, request, _session_for(request, trader))
        return response


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request) -> HTMLResponse:
    visits.count(request, visits.LOGIN, signed_out=current_session(request) is None)
    return page(request, "login.html", title="Sign in", link_card=door.card(request))


@router.post("/login")
def login(
    request: Request,
    login_id: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(None),
):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)

    # Read as sign-up stored it: a phone keyboard adds a space after a suggested word.
    login_id = auth.login_id_as_stored(login_id)
    # Before the password is checked, so a guess past the cap learns nothing even if it is right.
    state, connection = request.app.state, limits.connection(request)
    wait = max(
        state.login_ids.wait_seconds(login_id), state.login_connections.wait_seconds(connection)
    )
    if wait:
        return limits.with_retry_after(
            page(
                request,
                "login.html",
                status_code=429,
                title="Sign in",
                error=limits.logins_refused(wait),
            ),
            wait,
        )

    with make_session(request.app.state.engine) as sess:
        trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).first()
        ok = trader is not None and auth.verify_password(trader.password_hash, password)
        if not ok or trader is None:
            state.login_ids.add(login_id)
            state.login_connections.add(connection)
            # One answer for an unknown login id and a wrong password alike.
            return page(
                request, "login.html", status_code=400, title="Sign in", error=SIGN_IN_FAILED
            )

        session = _session_for(request, trader)
        response = RedirectResponse(after_sign_in(request, sess, trader), status_code=303)
        _set_session_cookie(response, request, session)
        response.delete_cookie(day_in.RETURN_COOKIE, path="/")
        return response


@router.post("/logout")
def logout(request: Request, csrf_token: str = Form(None)):
    if not require_csrf(request, csrf_token):
        return HTMLResponse("Form expired. Reload the page and try again.", status_code=403)
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return response


def _upload_changes(sess, trader: m.Trader) -> dict[int, dv.UploadChange]:
    """What each upload changed, by import id, for every upload that followed another.

    A rejected file writes no day versions, so it neither has a change nor counts as
    the upload before one. The first file read has nothing to compare with. That is
    asked of the order of the files, not of rows_before: a later file holding only new
    days also has no rows before it.
    """
    versions = sess.scalars(
        select(m.TradingDayVersion).where(m.TradingDayVersion.trader_id == trader.id)
    ).all()
    by_import: dict[int, list[m.TradingDayVersion]] = {}
    for version in versions:
        by_import.setdefault(version.import_id, []).append(version)
    return {
        import_id: dv.upload_change(by_import[import_id]) for import_id in sorted(by_import)[1:]
    }


@router.get("/account", response_class=HTMLResponse)
def account(request: Request):
    with make_session(request.app.state.engine) as sess:
        trader = current_trader(request, sess)
        if trader is None:
            return RedirectResponse("/login", status_code=303)
        return account_page(request, sess, trader)


def account_page(
    request: Request,
    sess,
    trader: m.Trader,
    new_key: str | None = None,
    google_error: str | None = None,
    status_code: int = 200,
    recovery_note: str | None = None,
):
    """Your account; ``new_key`` is an API key just made, shown on this one page and never
    again. ``google_error`` is the one line a Google connect or disconnect was refused with.

    Drawn on Home's wide page (``hs-body``) as one story. The broker shows once, in Your brokers,
    so the account chip is not drawn. Your uploads lists the newest
    ``your_accounts.UPLOADS_SHOWN``. The hero reads ``record`` (``your_accounts.record``) and the
    rows' first ``connect_href``.

    Your data and Settings' line come from ``your_accounts`` as finished words."""
    from services.production.api import your_accounts

    imports = sess.scalars(
        select(m.Import)
        .where(m.Import.trader_id == trader.id)
        .order_by(m.Import.id.desc())
        .limit(your_accounts.UPLOADS_SHOWN)
    ).all()
    current = loader.current_import(sess, trader)
    read_again_id = current.id if current and pl.read_again_due(sess, current) else None
    if read_again_id is not None and all(imp.id != read_again_id for imp in imports):
        # The upload his record reads, due a re-read, is older than the newest few: it is
        # listed after them, so its offer to read it again is still on the page.
        imports = [*imports, current]
    return page(
        request,
        "account.html",
        status_code=status_code,
        title="Your account",
        body_class="hs-body",
        account_chip=None,
        display_name=trader.display_name,
        login_id=trader.login_id,
        imports=imports,
        changes=_upload_changes(sess, trader),
        read_again_id=read_again_id,
        reads_again={imp.id for imp in imports if persist.read_with_newer_code(sess, imp)},
        api_keys=api_keys.live(sess, trader),
        new_key=new_key,
        developers=api_keys.DEVELOPERS,
        your_accounts=your_accounts.for_trader(sess, trader),
        accounts_words=your_accounts,
        record=your_accounts.record(sess, trader),
        your_data=your_accounts.your_data(),
        most_you_lose=your_accounts.most_you_lose(sess, trader),
        google=sess.scalars(
            select(m.GoogleSignIn).where(m.GoogleSignIn.trader_id == trader.id)
        ).first(),
        has_password=auth.has_password(trader.password_hash),
        google_error=google_error,
        recovery=sess.scalars(
            select(m.RecoveryEmail).where(m.RecoveryEmail.trader_id == trader.id)
        ).first(),
        recovery_note=recovery_note,
        day_in_on=day_in.is_on(trader),
        day_in_address=day_in.address(sess, trader) is not None,
    )
