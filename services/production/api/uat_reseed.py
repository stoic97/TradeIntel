"""Re-create the staging test accounts and their uploads after a refresh.

``deploy/refresh-staging.sh`` restores production's backup, which wipes the accounts the UAT
testers made on staging, so each tester signed up and uploaded the team's export again after
every refresh. A root-only seed file on the droplet lists them; this reads it and, for each
line, makes the account, records its consent and imports the upload beside it, through the same
code the admin ``import`` command uses.

The seed file, one account a line (``#`` starts a comment)::

    login_id|password|/path/to/upload

The login id holds no ``|``, and the upload path none either; the password may hold anything,
including ``|``, because the password is whatever lies between the first and the last one. The
upload may be left empty (``login_id|password|``) for an account with no file.

**Nothing it prints names an account.** A login, a password, a file name and an exception's
text are all private on a droplet whose output is pasted into chats and tickets. It prints how
many accounts it made, and for the ones it could not, the line number and a fixed reason.

**It never harms what it did not make.** A login the restored database already holds belongs to
someone production's backup carried over: it is left exactly as it is and reported. A seed file
other users can read is not used. A missing file is not an error: there is nothing to seed.
Nothing here is imported by the app, and the refresh script names staging's own database and
file store, so production is never reached.
"""

from __future__ import annotations

import logging
import stat
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from services.production.accounts import auth
from services.production.accounts import consent as cs
from services.production.api import cli
from services.production.api.routes_identity import LOGIN_ID_MAX, SAMPLE_LOGIN_ID
from services.production.db import models as m
from services.production.db.session import make_session
from services.shared.schemas import scope_v1 as s

log = logging.getLogger(__name__)

NONE = "no test accounts re-seeded"


@dataclass
class Result:
    done: int = 0
    failed: list[tuple[int, str]] = field(default_factory=list)  # (line number, a fixed reason)
    note: str | None = None

    def lines(self) -> list[str]:
        if self.done == 0:
            head = NONE
        else:
            head = f"{self.done} test account{'' if self.done == 1 else 's'} re-seeded"
        out = [head]
        if self.note:
            out.append(self.note)
        if self.failed:
            out.append(f"{len(self.failed)} could not be re-seeded:")
            out.extend(f"  line {number}: {why}" for number, why in self.failed)
        return out


def _lines(seed: Path) -> list[tuple[int, str]]:
    found = []
    for number, raw in enumerate(seed.read_text(encoding="utf-8").splitlines(), start=1):
        if raw.strip() and not raw.lstrip().startswith("#"):
            found.append((number, raw.rstrip("\r\n")))
    return found


def _split(line: str) -> tuple[str, str, str] | None:
    if line.count("|") < 2:
        return None
    login_id, rest = line.split("|", 1)
    password, upload = rest.rsplit("|", 1)
    return auth.login_id_as_stored(login_id), password, upload.strip()


def _make_account(engine, login_id: str, password: str) -> int:
    """The trader, with the consent a sign-up and the consent page would have recorded."""
    text = cs.CURRENT
    now = datetime.now(UTC)
    with make_session(engine) as sess:
        trader = m.Trader(
            display_name=login_id,
            login_id=login_id,
            password_hash=auth.hash_password(password),
            created_at=now,
        )
        sess.add(trader)
        sess.flush()
        sess.add(
            m.AdminAction(actor="reseed-uat", action="reseed_uat_account", target=None, at=now)
        )
        for purpose in text.purposes:
            if purpose.enum is s.ConsentPurpose.DIAGNOSIS:  # the one an upload needs
                sess.add(
                    m.ConsentEvent(
                        trader_id=trader.id,
                        purpose=purpose.enum,
                        scope="v1",
                        terms_version=text.version,
                        granted=True,
                        at=now,
                        method="web",
                        wording_shown=cs.wording_for(purpose, text),
                    )
                )
        sess.commit()
        return trader.id


def _one(engine, line: str) -> str | None:
    """Seed one line. None when it is done, else the fixed reason it is not."""
    parts = _split(line)
    if parts is None:
        return "not login_id|password|upload"
    login_id, password, upload = parts
    if not login_id or len(login_id) > LOGIN_ID_MAX or login_id == SAMPLE_LOGIN_ID:
        return "the login id is not one an account can have"
    if len(password) < auth.MIN_PASSWORD_LENGTH:
        return f"the password is under {auth.MIN_PASSWORD_LENGTH} characters"
    book = Path(upload) if upload else None
    if book is not None and not book.is_file():
        return "its upload is missing or not a file"
    with make_session(engine) as sess:
        if sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).first():
            return "the login id already exists, so it was left as it is"
    trader_id = _make_account(engine, login_id, password)
    if book is None:
        return None
    try:
        with make_session(engine) as sess:
            trader = sess.scalars(select(m.Trader).where(m.Trader.id == trader_id)).one()
            imp = cli.import_file(sess, trader, book, production=True)
            refused = imp.outcome is s.ImportOutcome.REJECTED
    except Exception as exc:  # noqa: BLE001 - one account's failure must not stop the rest
        return f"the account was made but its upload failed ({type(exc).__name__})"
    return "the account was made but its upload was refused" if refused else None


def reseed(engine, seed: Path) -> Result:
    """Seed every line of ``seed``. Never raises: whatever goes wrong is in the result."""
    result = Result()
    try:
        if not seed.is_file():
            return result
        if stat.S_IMODE(seed.stat().st_mode) & 0o077:
            result.note = (
                "the seed file can be read by others, so it was not used: set it to mode 600"
            )
            return result
        lines = _lines(seed)
    except Exception as exc:  # noqa: BLE001
        result.note = f"the seed file could not be read ({type(exc).__name__})"
        return result
    for number, line in lines:
        try:
            why = _one(engine, line)
        except Exception as exc:  # noqa: BLE001
            why = f"failed ({type(exc).__name__})"
        if why is None:
            result.done += 1
        else:
            result.failed.append((number, why))
    return result
