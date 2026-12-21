"""The path from the link to a first report, counted: the door, the sample's home and the login
screen, each time the server serves one to someone signed out.

A count of pages served, a day and a step at a time, and nothing else: no address, no cookie, no
user agent, no id. The visitor's request is looked at once, to tell a person's browser from a
link-preview fetcher or a crawler, and none of it is kept. A trader who opens the door twice
counts twice, and the team's own visits are in the count. A failed count never breaks the page.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import cast
from zoneinfo import ZoneInfo

from fastapi import Request
from sqlalchemy import CursorResult, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from services.production.db import models as m
from services.production.db.session import make_session

log = logging.getLogger(__name__)

INDIA_ZONE = ZoneInfo("Asia/Kolkata")
DOOR, SAMPLE, LOGIN = "door", "sample", "login"
STEPS = (DOOR, SAMPLE, LOGIN)

FETCHERS = (
    "bot",  # Googlebot, bingbot, Twitterbot, Slackbot, TelegramBot, Discordbot, LinkedInBot...
    "crawler",
    "spider",
    "slurp",
    "facebookexternalhit",
    "facebot",
    "whatsapp",
    "skype",
    "embedly",
    "preview",
    "headlesschrome",
)
"""Parts of a user agent that name a link-preview fetcher or a known crawler, lower case."""


def _now() -> datetime:
    return datetime.now(UTC)


def is_fetcher(user_agent: str | None) -> bool:
    """True for a link-preview fetcher or a known crawler: read once, never kept."""
    agent = (user_agent or "").lower()
    return any(part in agent for part in FETCHERS)


def _add_one(sess: Session, day: date, step: str) -> None:
    """One more for this day and step: add to its row, or make the row with one in it."""
    row = m.VisitCount
    bump = update(row).where(row.day == day, row.step == step).values(n=row.n + 1)
    if cast(CursorResult, sess.execute(bump)).rowcount:
        return
    try:
        with sess.begin_nested():
            sess.add(row(day=day, step=step, n=1))
    except IntegrityError:  # another request made the day's row first
        sess.execute(bump)


def count(request: Request, step: str, *, signed_out: bool) -> None:
    """Add one to today's count of ``step``, unless a fetcher or a crawler asked, or the visitor
    is signed in (the route says which). Only the step and the India day are written."""
    if step not in STEPS:
        raise ValueError(step)
    if not signed_out or is_fetcher(request.headers.get("user-agent")):
        return
    day = _now().astimezone(INDIA_ZONE).date()
    try:
        with make_session(request.app.state.engine) as sess:
            _add_one(sess, day, step)
            sess.commit()
    except (SQLAlchemyError, RuntimeError):  # a count that fails must not fail the page
        log.warning("visit count for %s not written", step)
