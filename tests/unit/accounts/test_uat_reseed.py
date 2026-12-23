"""TICKET-1263: a staging refresh re-creates the UAT test accounts and their uploads.

Gate lines pinned here:

1. Every account in the root-only seed file is re-created, consented, able to sign in, and has
   the upload listed beside it imported, so it lands on its Home with nothing for the tester
   to do.
2. Logins, passwords and the upload's path never appear in what the command prints; it prints
   only how many accounts it re-seeded.
3. No seed file: it succeeds and says "no test accounts re-seeded". A failed account never
   stops the others, and never exits non-zero.
4. The refresh script runs the step before staging starts, with its own database and files
   named (so production cannot be reached), and its first-install notes say how to create and
   change the seed file.

The seed file, the logins, the passwords and the upload below are all made up.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from sqlalchemy import select

from services.production.accounts import consent as cs
from services.production.api import cli
from services.production.api.routes_consent import has_diagnosis_consent
from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers import worlds
from tests.helpers.form_token import token_for

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "deploy" / "refresh-staging.sh"

# Made up. Nothing here is anyone's login, password or tradebook.
ONE = ("uat-one", "made-up-password-one")
TWO = ("uat-two", "made-up-pass|word:two")  # a separator character inside a password is legal
SECRETS = (*ONE, *TWO)

BOOK = (
    "Date,Time,Name,Buy/Sell,Order,Exchange,Segment,Quantity/Lot,"
    "Trade Price,Trade Value,Status\n"
    "2026-10-14,09:20:01,WIDGETOIL 19 NOV 5000 CALL,BUY,INTRADAY,MCX,"
    "Commodity,100,52.00,5200.00,Traded\n"
    "2026-10-14,10:11:30,WIDGETOIL 19 NOV 5000 CALL,SELL,INTRADAY,MCX,"
    "Commodity,100,52.15,5215.00,Traded\n"
)


def _seed(tmp_path: Path, lines: list[str], mode: int = 0o600) -> Path:
    seed = tmp_path / "staging-uat.env"
    seed.write_text("# made up\n" + "\n".join(lines) + "\n", encoding="utf-8")
    seed.chmod(mode)
    return seed


def _book(tmp_path: Path, name: str) -> Path:
    book = tmp_path / name
    book.write_text(BOOK, encoding="utf-8")
    return book


def _run(capsys, seed: Path) -> tuple[int, str]:
    """Run the command as the refresh script does; its exit code and everything it printed."""
    capsys.readouterr()
    code = 0
    try:
        cli.main(["--db", os.environ["SCOPE_DB"], "reseed-uat", "--file", str(seed)])
    except SystemExit as stop:
        code = stop.code if isinstance(stop.code, int) else 1
    seen = capsys.readouterr()
    return code, seen.out + seen.err


def _sign_in(login_id: str, password: str):
    client = worlds.signed_out()
    token = token_for(client)
    reply = client.post(
        "/login",
        data={"login_id": login_id, "password": password, "csrf_token": token},
        follow_redirects=False,
    )
    return client, reply


def test_each_account_is_created_consented_able_to_sign_in_and_has_its_import(
    tmp_path, capsys, engine
):
    seed = _seed(
        tmp_path,
        [
            f"{ONE[0]}|{ONE[1]}|{_book(tmp_path, 'one.csv')}",
            f"{TWO[0]}|{TWO[1]}|{_book(tmp_path, 'two.csv')}",
        ],
    )
    code, printed = _run(capsys, seed)
    assert code == 0, printed
    assert printed.strip() == "2 test accounts re-seeded"

    with make_session(engine) as sess:
        for login_id, _ in (ONE, TWO):
            trader = sess.scalars(select(m.Trader).where(m.Trader.login_id == login_id)).one()
            assert has_diagnosis_consent(sess, trader), login_id
            events = sess.scalars(
                select(m.ConsentEvent).where(m.ConsentEvent.trader_id == trader.id)
            ).all()
            assert {e.terms_version for e in events} == {cs.CURRENT.version}
            trips = sess.scalars(
                select(m.Trip)
                .join(m.Import, m.Trip.import_id == m.Import.id)
                .where(m.Import.trader_id == trader.id)
            ).all()
            assert len(trips) == 1, login_id  # the made-up book is one round trip

    for login_id, password in (ONE, TWO):
        client, reply = _sign_in(login_id, password)
        assert reply.status_code == 303, login_id
        assert reply.headers["location"] == "/", f"{login_id} needs something done first"
        assert client.get("/").status_code == 200


def test_the_wrong_password_still_does_not_sign_in(tmp_path, capsys):
    seed = _seed(tmp_path, [f"{ONE[0]}|{ONE[1]}|{_book(tmp_path, 'one.csv')}"])
    assert _run(capsys, seed)[0] == 0
    _, reply = _sign_in(ONE[0], "made-up-password-wrong")
    assert reply.status_code == 400


def test_nothing_it_prints_names_a_login_a_password_or_a_file(tmp_path, capsys):
    book = _book(tmp_path, "one.csv")
    seed = _seed(
        tmp_path,
        [f"{ONE[0]}|{ONE[1]}|{book}", f"{TWO[0]}|{TWO[1]}|{tmp_path / 'not-there.csv'}"],
    )
    _, printed = _run(capsys, seed)
    for secret in (*SECRETS, str(book), book.name, "not-there", str(seed)):
        assert secret not in printed, secret


def test_no_seed_file_is_a_success_that_says_so(tmp_path, capsys):
    code, printed = _run(capsys, tmp_path / "no-such-seed.env")
    assert code == 0
    assert printed.strip() == "no test accounts re-seeded"


def test_an_empty_seed_file_is_the_same(tmp_path, capsys):
    code, printed = _run(capsys, _seed(tmp_path, []))
    assert code == 0
    assert printed.strip() == "no test accounts re-seeded"


def test_one_account_failing_leaves_the_others_and_the_exit_code_zero(tmp_path, capsys, engine):
    seed = _seed(
        tmp_path,
        [
            f"{ONE[0]}|{ONE[1]}|{tmp_path / 'not-there.csv'}",  # its upload is missing
            f"{TWO[0]}|{TWO[1]}|{_book(tmp_path, 'two.csv')}",
        ],
    )
    code, printed = _run(capsys, seed)
    assert code == 0, printed
    assert printed.splitlines()[0] == "1 test account re-seeded"
    assert "1 could not be" in printed
    _, reply = _sign_in(TWO[0], TWO[1])
    assert reply.headers["location"] == "/"
    with make_session(engine) as sess:
        # The broken one is kept out entirely, not left half made.
        assert sess.scalars(select(m.Trader).where(m.Trader.login_id == ONE[0])).first() is None


def test_a_malformed_line_is_one_failure_not_a_crash(tmp_path, capsys):
    seed = _seed(
        tmp_path,
        ["this line has no separators", f"{TWO[0]}|{TWO[1]}|{_book(tmp_path, 'two.csv')}"],
    )
    code, printed = _run(capsys, seed)
    assert code == 0, printed
    assert printed.splitlines()[0] == "1 test account re-seeded"
    assert "this line has" not in printed


def test_a_login_the_restored_backup_already_holds_is_left_alone(tmp_path, capsys, engine):
    """The restored database is production's copy: a real trader's login must never be
    taken over by a seed line, nor its password changed."""
    from datetime import UTC, datetime

    with make_session(engine) as sess:
        sess.add(
            m.Trader(
                display_name="held",
                login_id=ONE[0],
                password_hash="(restored)",
                created_at=datetime.now(UTC),
            )
        )
        sess.commit()
    seed = _seed(tmp_path, [f"{ONE[0]}|{ONE[1]}|{_book(tmp_path, 'one.csv')}"])
    code, printed = _run(capsys, seed)
    assert code == 0
    assert printed.splitlines()[0] == "no test accounts re-seeded"
    with make_session(engine) as sess:
        held = sess.scalars(select(m.Trader).where(m.Trader.login_id == ONE[0])).one()
        assert held.password_hash == "(restored)"
        assert sess.scalars(select(m.Import)).first() is None


def test_a_seed_file_others_can_read_is_not_used(tmp_path, capsys, engine):
    seed = _seed(tmp_path, [f"{ONE[0]}|{ONE[1]}|{_book(tmp_path, 'one.csv')}"], mode=0o644)
    code, printed = _run(capsys, seed)
    assert code == 0
    assert printed.splitlines()[0] == "no test accounts re-seeded"
    assert "mode 600" in printed
    with make_session(engine) as sess:
        assert sess.scalars(select(m.Trader)).first() is None


def test_running_it_twice_does_not_make_a_second_account(tmp_path, capsys, engine):
    seed = _seed(tmp_path, [f"{ONE[0]}|{ONE[1]}|{_book(tmp_path, 'one.csv')}"])
    assert _run(capsys, seed)[1].strip() == "1 test account re-seeded"
    assert _run(capsys, seed)[1].splitlines()[0] == "no test accounts re-seeded"
    with make_session(engine) as sess:
        assert len(sess.scalars(select(m.Trader)).all()) == 1
        assert len(sess.scalars(select(m.Import)).all()) == 1


# ---- deploy/refresh-staging.sh ----


def _body() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    return text[text.index("set -Eeuo pipefail") :]


def test_the_refresh_re_seeds_before_staging_starts_and_before_the_checkout_is_handed_back():
    body = _body()
    assert "reseed-uat" in body
    seed = body.index("reseed-uat")
    assert body.index("uv sync --frozen --no-dev --no-group research") < seed
    assert seed < body.index('chown -R scope:scope "$STAGING"')  # root wrote it; scope must own it
    assert body.index('chown -R scope:scope "$STAGING"') < body.index('systemctl start "$SERVICE"')


def test_the_step_is_pointed_at_staging_alone_whatever_the_env_file_says():
    body = _body()
    assert "reseed-uat" in body
    step = body[body.index("reseed-uat") - 600 : body.index("reseed-uat") + 400]
    assert 'SCOPE_DB="sqlite:///$DATA/scope.db"' in step
    assert 'SCOPE_FILES="$DATA/files"' in step
    assert "/srv/scope/" not in body.replace("/srv/scope-staging", "").replace(
        "/srv/scope/data/market", ""
    )


def _step_six(tmp_path: Path, *, uv: str, seed: bool = True) -> subprocess.CompletedProcess:
    """Step 6 of the script, run for real under the script's own shell options and ERR trap,
    with a fake `uv`, a fake `chown`, and an env file that names the PRODUCTION database."""
    body = _body()
    step = body[body.index('step "6/9') : body.index('step "7/9')]
    for name, text in {"uv": uv, "chown": 'echo chown >> "$TRACE"\n'}.items():
        fake = tmp_path / name
        fake.write_text("#!/usr/bin/env bash\n" + text, encoding="utf-8")
        fake.chmod(0o755)
    (tmp_path / "staging.env").write_text(
        "SCOPE_FILE_KEY=a-made-up-key\nSCOPE_DB=sqlite:////srv/scope/data/scope.db\n"
        "SCOPE_FILES=/srv/scope/data/files\n",
        encoding="utf-8",
    )
    if seed:
        (tmp_path / "seed").write_text("made-up\n", encoding="utf-8")
    script = (
        "set -Eeuo pipefail\n"
        "trap 'echo \"FAILED at step: $STEP\" >&2; exit 1' ERR\n"
        'step() { STEP="$1"; echo "==> $1"; }\n'
        f'STAGING="{tmp_path}"; DATA="{tmp_path}/data"\n'
        f'UAT_SEED="{tmp_path}/seed"; STAGING_ENV="{tmp_path}/staging.env"\n'
        + step
        + 'echo "reached the end"\n'
    )
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "TRACE": str(tmp_path / "trace"),
        "HOME": str(tmp_path),
    }
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, env=env, check=False
    )


def test_a_failed_re_seed_cannot_stop_the_refresh_or_leak_what_it_said(tmp_path):
    result = _step_six(tmp_path, uv='echo "made-up-password-one is in this line" >&2; exit 1\n')
    shown = result.stdout + result.stderr
    assert result.returncode == 0, shown
    assert "reached the end" in result.stdout, shown
    assert "chown" in (tmp_path / "trace").read_text(encoding="utf-8")  # the hand-back still ran
    assert "staging starts without" in result.stdout
    assert "made-up-password-one" not in shown


def test_the_step_hands_the_command_staging_s_own_database_whatever_the_env_file_says(tmp_path):
    asked = tmp_path / "asked"
    result = _step_six(
        tmp_path,
        uv=f'echo "$SCOPE_DB|$SCOPE_FILES|$SCOPE_FILE_KEY|$*" > "{asked}"\necho "2 test accounts re-seeded"\n',
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 test accounts re-seeded" in result.stdout
    db, files, key, rest = asked.read_text(encoding="utf-8").strip().split("|", 3)
    assert db == f"sqlite:///{tmp_path}/data/scope.db"
    assert files == f"{tmp_path}/data/files"
    assert key == "a-made-up-key"  # the env file still supplies the key
    assert f"--db {db} reseed-uat --file {tmp_path}/seed" in rest


def test_with_no_seed_file_the_step_does_not_even_run_the_command(tmp_path):
    result = _step_six(tmp_path, uv="exit 1\n", seed=False)
    assert result.returncode == 0
    assert result.stdout.count("no test accounts re-seeded") == 1


def test_the_first_install_notes_say_how_to_create_and_change_the_seed_file():
    text = SCRIPT.read_text(encoding="utf-8")
    notes = text[text.index("FIRST INSTALL") : text.index("set -Eeuo pipefail")]
    assert "staging-uat" in notes
    assert "/etc/scope/staging-uat.env" in notes
    assert "install -m 600 -o root -g root /dev/null /etc/scope/staging-uat.env" in notes
    assert "login_id|password|/path/to/upload" in notes
    assert "change" in notes.lower() and "no test accounts re-seeded" in notes
    assert os.path.exists(SCRIPT)
