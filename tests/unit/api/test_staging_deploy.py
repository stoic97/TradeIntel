"""TICKET-948: staging is the production app with five unit lines changed, behind a password,
refreshed by one script that never touches production.

These read the files in deploy/. What only the droplet can show (the 401, the certificate,
yesterday's traders on staging) is checked on the box, in the PR.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path("deploy")
SCRIPT = DEPLOY / "refresh-staging.sh"
RUNBOOK = Path("docs/runbooks/deploy.md")


def _directives(path):
    """A unit's settings, comments dropped, continuation lines joined."""
    text = path.read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [ln.strip() for ln in text.splitlines()]
    return [re.sub(r"\s+", " ", ln) for ln in lines if ln and not ln.startswith("#")]


def _key(line):
    return line.split("=", 1)[0]


def test_the_staging_unit_differs_from_production_in_the_five_permitted_lines_only():
    prod, staging = (
        _directives(DEPLOY / "scope.service"),
        _directives(DEPLOY / "scope-staging.service"),
    )
    assert [_key(ln) for ln in prod] == [_key(ln) for ln in staging]
    changed = {_key(a) for a, b in zip(prod, staging, strict=True) if a != b}
    assert changed == {
        "Description",
        "WorkingDirectory",
        "EnvironmentFile",
        "ExecStart",
        "ReadWritePaths",
    }


def test_the_staging_unit_can_write_only_its_own_data():
    staging = dict(
        ln.split("=", 1) for ln in _directives(DEPLOY / "scope-staging.service") if "=" in ln
    )
    assert staging["ReadWritePaths"] == "/srv/scope-staging/data"
    assert staging["ProtectSystem"] == "strict"
    assert staging["EnvironmentFile"] == "/etc/scope/staging.env"
    assert staging["WorkingDirectory"] == "/srv/scope-staging"
    start = staging["ExecStart"]
    assert start.startswith("/srv/scope-staging/.venv/bin/uvicorn ")
    assert "--port 8001" in start and "--host 127.0.0.1" in start
    # Rate limits count by address (TICKET-847): staging sits behind the same Caddy.
    assert "--proxy-headers --forwarded-allow-ips 127.0.0.1" in start


def test_the_refresh_script_never_names_production_except_its_backups():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "/srv/scope/" not in text
    assert re.findall(r"/srv/scope\b(?!-staging)", text) == []
    assert "/var/backups/scope" in text
    assert "never backed up" in text.lower()


def test_the_refresh_script_does_the_steps_in_order():
    text = SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("set -Eeuo pipefail") :]
    steps = [
        'systemctl stop "$SERVICE"',
        '"$BACKUPS"/scope-*.db',
        'rm -f "$DATA/scope.db"',
        ".restore",
        '"$BACKUPS"/files-*.tar.gz',
        "fetch --quiet --tags origin",
        '--detach "$REF_SHA"',
        "uv sync --frozen --no-dev --no-group research",
        'chown -R scope:scope "$STAGING"',
        'systemctl start "$SERVICE"',
        "Application startup complete",
        "https://$HOST/health",
    ]
    at = [body.index(s) for s in steps]
    assert at == sorted(at), steps
    assert body.count('step "') == 9
    assert "FAILED at step" in body  # a failure names its step and exits non-zero


def test_the_runbook_says_staging_can_run_the_sha_a_train_will_tag():
    """TICKET-1003 gate 6: the Staging section and step a both say it."""
    text = RUNBOOK.read_text(encoding="utf-8")
    staging = text[text.index("## Staging") : text.index("## The release train")]
    step_a = text[text.index("### a. ") : text.index("### b. ")]
    assert "refresh-staging.sh 09919b5" in staging
    assert "REFRESH_STAGING_CHECK_ONLY" in staging
    assert "refused before" in staging
    assert "refresh-staging.sh 09919b5" in step_a
    assert "split into two tags" in step_a
    assert "(origin/main)" in step_a
    assert "(ref 09919b5, not" in step_a
    assert "git pull" not in text


def test_the_refresh_script_takes_one_optional_ref_defaulting_to_main():
    """TICKET-1003: no argument keeps today's behaviour; one argument is a tag or sha."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'REF="${1:-origin/main}"' in text
    assert "--detach origin/main" not in text
    assert '--detach "$REF_SHA"' in text


def test_the_ref_is_judged_before_anything_stops():
    """TICKET-1003: a typo must leave staging running what it was running."""
    text = SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("set -Eeuo pipefail") :]
    stop = body.index('systemctl stop "$SERVICE"')
    assert "fetch --quiet --tags --prune origin" in body
    assert body.index("fetch --quiet --tags --prune origin") < stop
    assert "rev-parse --verify --quiet" in body
    assert body.index("rev-parse --verify --quiet") < stop
    assert "merge-base --is-ancestor" in body
    assert body.index("merge-base --is-ancestor") < stop


def _ref_rule(text):
    """The sha pattern the script tests an argument against, as written in the script."""
    m = re.search(r'\[\[ "\$REF" =~ (\S+) \]\]', text)
    assert m, "the script does not test the ref against a sha pattern"
    return re.compile(m.group(1))


def test_only_a_tag_or_a_sha_is_accepted_as_the_ref():
    """TICKET-1003 review: a branch name moves, so main, HEAD and origin/main~3 are refused."""
    text = SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("set -Eeuo pipefail") :]
    assert 'show-ref --verify --quiet "refs/tags/$REF"' in body
    rule = _ref_rule(body)
    for refused in ("main", "HEAD", "origin/main~3", "origin/main", "feat/x"):
        assert not rule.match(refused), refused
    for accepted in ("09919b5", "09919b5" + "a" * 33):
        assert rule.match(accepted), accepted
    assert not rule.match("09919b")  # six characters is not a sha
    assert not rule.match("09919B5")  # git prints lower case


def test_the_tag_or_sha_rule_runs_after_the_fetch_and_before_the_ancestor_test_and_the_stop():
    text = SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("set -Eeuo pipefail") :]
    assert 'show-ref --verify --quiet "refs/tags/$REF"' in body
    rule = body.index('show-ref --verify --quiet "refs/tags/$REF"')
    assert body.index("fetch --quiet --tags --prune origin") < rule
    assert rule < body.index("merge-base --is-ancestor")
    assert rule < body.index('systemctl stop "$SERVICE"')
    assert "neither a tag nor a sha" in body
    assert "Nothing was stopped." in body[body.index("neither a tag nor a sha") :][:300]


def test_no_argument_still_means_origin_main():
    """The default is not a sha or a tag, so the rule must only judge an argument."""
    body = SCRIPT.read_text(encoding="utf-8")
    assert '"${1:-}"' in body


def test_a_ref_that_does_not_resolve_is_refused():
    body = SCRIPT.read_text(encoding="utf-8")
    assert "does not resolve to a commit" in body
    assert "Nothing was stopped." in body


def test_a_ref_that_is_not_on_main_is_refused():
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'merge-base --is-ancestor "$REF_SHA" origin/main' in body
    assert "is not on origin/main" in body


def test_both_refusals_name_the_step():
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'STEP="checking the ref"' in body
    assert "FAILED at step" in body


def test_step_4_names_and_prints_the_commit_it_checked_out():
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'step "4/9 check out $REF"' in body
    assert "log -1 --format='%h %s'" in body


def test_the_last_line_says_which_ref_staging_runs():
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'echo "Staging is refreshed and running $version (origin/main)."' in body
    assert 'echo "Staging is refreshed and running $version (ref $REF, not main)."' in body


def test_a_ref_can_be_checked_without_changing_anything():
    """The droplet rehearsal: judge the ref, stop before step 1/9."""
    text = SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("set -Eeuo pipefail") :]
    assert "REFRESH_STAGING_CHECK_ONLY" in body
    assert body.index("REFRESH_STAGING_CHECK_ONLY") < body.index('systemctl stop "$SERVICE"')


def test_the_script_still_sets_up_no_automatic_refresh():
    low = SCRIPT.read_text(encoding="utf-8").lower()
    for banned in ("oncalendar", "crontab", "systemd-run", ".timer"):
        assert banned not in low, banned


def test_the_refresh_script_parses():
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash here")
    subprocess.run([bash, "-n", str(SCRIPT)], check=True)


def _block(caddyfile, host):
    start = caddyfile.index(f"\n{host} {{")
    depth, i = 0, caddyfile.index("{", start)
    for j in range(i, len(caddyfile)):
        depth += {"{": 1, "}": -1}.get(caddyfile[j], 0)
        if depth == 0:
            return caddyfile[i : j + 1]
    raise AssertionError("unbalanced")


def test_every_staging_path_sits_behind_the_password_robots_included():
    caddy = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    block = _block(caddy, "staging.scope.plusev.in")
    assert "basic_auth {" in block
    assert (
        block.index("basic_auth") < block.index("handle /robots.txt") < block.index("reverse_proxy")
    )
    assert "reverse_proxy 127.0.0.1:8001" in block
    assert "Disallow: /" in block
    prod = _block(caddy, "scope.plusev.in")
    for header in re.findall(r"^\t\t(\S+) ", prod[prod.index("header {") :], flags=re.MULTILINE):
        assert f"\t\t{header} " in block, header


def test_no_password_hash_is_committed():
    caddy = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    assert re.search(r"\$2[aby]\$\d\d\$", caddy) is None
    assert "{$SCOPE_STAGING_USER} {$SCOPE_STAGING_HASH}" in caddy


def test_the_env_example_names_every_setting_with_a_comment_and_no_real_value():
    lines = (DEPLOY / "staging.env.example").read_text(encoding="utf-8").splitlines()
    settings = {}
    for n, line in enumerate(lines):
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            settings[key] = value
            assert lines[n - 1].startswith("#"), f"{key} has no comment above it"
    assert set(settings) == {
        "SCOPE_SECRET_KEY",
        "SCOPE_FILE_KEY",
        "SCOPE_DB",
        "SCOPE_FILES",
        "SCOPE_PRODUCTION",
        "ADMIN_LOGIN_IDS",
        "SCOPE_MARKET_DIR",
    }
    # TICKET-997: staging reads production's day files; its unit can write only its own data.
    assert settings["SCOPE_MARKET_DIR"] == "/srv/scope/data/market"
    assert settings["SCOPE_PRODUCTION"] == "1"
    assert settings["SCOPE_DB"] == "sqlite:////srv/scope-staging/data/scope.db"
    assert settings["SCOPE_FILES"] == "/srv/scope-staging/data/files"
    for key in ("SCOPE_SECRET_KEY", "SCOPE_FILE_KEY", "ADMIN_LOGIN_IDS"):
        assert "-" in settings[key] and len(settings[key]) < 45, f"{key} looks like a real value"


# TICKET-1442: staging refreshes itself each night at 02:00 India time, and stays put while
# the founder's pin file exists. The units are read as files; the pin path is run in bash with
# systemctl, git, id and the rest stubbed, so no test touches a box.

NIGHTLY_SERVICE = DEPLOY / "scope-staging-refresh.service"
NIGHTLY_TIMER = DEPLOY / "scope-staging-refresh.timer"


def _settings(path):
    """Each setting of a unit as (key, value), in order; a key may repeat."""
    assert path.is_file(), f"{path} is missing"
    return [tuple(ln.split("=", 1)) for ln in _directives(path) if "=" in ln]


def test_the_timer_fires_once_a_night_at_two_india_time_and_never_catches_up():
    """TICKET-1442 gate 1: 02:00 India time, written with its zone so a UTC droplet is right."""
    timer = _settings(NIGHTLY_TIMER)
    keys = [k for k, _ in timer]
    assert [v for k, v in timer if k == "OnCalendar"] == ["*-*-* 02:00:00 Asia/Kolkata"]
    for other in (
        "OnBootSec",
        "OnStartupSec",
        "OnActiveSec",
        "OnUnitActiveSec",
        "OnUnitInactiveSec",
    ):
        assert other not in keys, other
    assert "RandomizedDelaySec" not in keys  # 02:00 means 02:00
    assert ("Persistent", "false") in timer  # a missed night never fires during the day
    assert ("Unit", "scope-staging-refresh.service") in timer
    assert ("WantedBy", "timers.target") in timer


def test_the_nightly_service_runs_the_kept_copy_with_no_argument():
    """TICKET-1442 gate 1: /usr/local/sbin/refresh-staging, no argument, so origin/main."""
    service = _settings(NIGHTLY_SERVICE)
    assert [v for k, v in service if k == "ExecStart"] == ["/usr/local/sbin/refresh-staging"]
    assert not [k for k, _ in service if k.startswith("Exec") and k != "ExecStart"]
    assert ("Type", "oneshot") in service
    # the night is told apart by the unit's environment, not by an argument
    assert ("Environment", "REFRESH_STAGING_NIGHTLY=1") in service


def test_neither_nightly_unit_writes_anywhere_but_staging():
    """TICKET-1442 gate 1. Only /srv/scope-staging (and a private /tmp) is writable to the run;
    production's checkout, data and backups are read-only to it, and the timer runs nothing."""
    service = dict(_settings(NIGHTLY_SERVICE))
    assert service["ProtectSystem"] == "strict"
    assert service["ReadWritePaths"] == "/srv/scope-staging"
    assert service["PrivateTmp"] == "yes"
    assert service["ProtectHome"] == "read-only"
    assert "UV_NO_CACHE=1" in [v for k, v in _settings(NIGHTLY_SERVICE) if k == "Environment"]
    timer_keys = {k for k, _ in _settings(NIGHTLY_TIMER)}
    assert not {k for k in timer_keys if k.startswith("Exec")}
    assert "ReadWritePaths" not in timer_keys
    for unit in (NIGHTLY_SERVICE, NIGHTLY_TIMER):
        settings = " ".join(_directives(unit))
        assert re.findall(r"/srv/scope\b(?!-staging)", settings) == [], unit
        assert "/var/backups" not in settings, unit
        assert "scope.env" not in settings, unit


def test_the_nightly_units_carry_no_secret_and_start_no_market_or_broker_sync():
    """TICKET-1442's Do not: no login id, password or key; no Fyers; no market or broker units."""
    for unit in (NIGHTLY_SERVICE, NIGHTLY_TIMER):
        keys = {k for k, _ in _settings(unit)}
        assert "EnvironmentFile" not in keys, unit
        low = " ".join(_directives(unit)).lower()
        for banned in ("fyers", "secret", "password", "_key", "login", "token", "market", "broker"):
            assert banned not in low, (unit, banned)


def test_the_nightly_run_is_over_long_before_the_market_opens():
    """TICKET-1442's Do not: never during market hours. Started at 02:00, killed by 02:30."""
    service = dict(_settings(NIGHTLY_SERVICE))
    assert service["TimeoutStartSec"] == "30min"


def test_the_pin_check_comes_first_on_the_nightly_path_and_only_there():
    """TICKET-1442 gate 2: after the constants (the host line), before the root check, the
    fetch and the stop; and only when the unit's REFRESH_STAGING_NIGHTLY is set."""
    text = SCRIPT.read_text(encoding="utf-8")
    body = text[text.index("set -Eeuo pipefail") :]
    assert 'PIN="${REFRESH_STAGING_PIN:-/etc/scope/staging-pin}"' in body
    check = body.index('if [ -n "${REFRESH_STAGING_NIGHTLY:-}" ] && [ -e "$PIN" ]; then')
    assert body.index("HOST=staging.scope.plusev.in") < check
    assert check < body.index('[ "$(id -u)" -eq 0 ]')
    assert check < body.index("fetch --quiet --tags --prune origin")
    assert check < body.index('systemctl stop "$SERVICE"')


def _run_script(tmp_path, *, nightly, pinned):
    """The script in bash with every command that touches a box stubbed to log its call."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash here")
    stubs, calls = tmp_path / "bin", tmp_path / "calls.log"
    stubs.mkdir()
    calls.write_text("", encoding="utf-8")
    for name in ("systemctl", "git", "sqlite3", "tar", "uv", "chown", "journalctl", "curl"):
        (stubs / name).write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{calls.as_posix()}"\nexit 0\n', encoding="utf-8"
        )
    (stubs / "id").write_text("#!/bin/sh\necho 0\n", encoding="utf-8")  # as if root
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    pin = tmp_path / "staging-pin"
    if pinned:
        pin.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("REFRESH_STAGING")}
    env["PATH"] = str(stubs) + os.pathsep + env["PATH"]
    env["REFRESH_STAGING_PIN"] = pin.as_posix()
    if nightly:
        env["REFRESH_STAGING_NIGHTLY"] = "1"
    run = subprocess.run(
        [bash, SCRIPT.as_posix()], env=env, capture_output=True, text=True, timeout=60
    )
    return run, calls.read_text(encoding="utf-8")


def test_a_pinned_night_changes_nothing_and_says_so_in_one_line(tmp_path):
    """TICKET-1442 gate 2: pin file present, nightly run: one line, exit 0, no command run."""
    run, calls = _run_script(tmp_path, nightly=True, pinned=True)
    assert run.returncode == 0, run.stderr
    lines = [ln for ln in run.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1, run.stdout
    assert "pinned" in lines[0] and "nothing" in lines[0]
    assert calls == ""  # no fetch, no stop, no restore


def test_an_unpinned_night_goes_on_to_the_refresh(tmp_path):
    run, _ = _run_script(tmp_path, nightly=True, pinned=False)
    assert "pinned" not in run.stdout
    # past the pin check: it stops at the checkout test, as there is no /srv/scope-staging here
    assert "is not a checkout" in run.stderr


def test_a_refresh_by_hand_ignores_the_pin(tmp_path):
    """TICKET-1442 gate 2: the founder's own refresh is not affected by the file."""
    run, _ = _run_script(tmp_path, nightly=False, pinned=True)
    assert "pinned" not in run.stdout
    assert "is not a checkout" in run.stderr


def test_the_script_no_longer_says_staging_is_never_refreshed_on_its_own():
    """TICKET-1442 reverses 1003's 'no timer or automatic refresh' line."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert "No cron and no auto-deploy" not in text
    assert "scope-staging-refresh" in text


def _staging_section():
    text = RUNBOOK.read_text(encoding="utf-8")
    return text[text.index("## Staging") : text.index("## The release train")]


def test_the_runbook_staging_section_says_it_refreshes_each_night_and_names_the_pin():
    """TICKET-1442 gate 3."""
    staging = _staging_section()
    assert "never on a timer" not in staging
    assert "02:00" in staging and "each night" in staging
    assert "gone by morning" in staging
    assert "/etc/scope/staging-pin" in staging and "founder" in staging
    assert "mid-UAT" in staging


PIN_ON = "install -m 600 -o root -g root /dev/null /etc/scope/staging-pin"
PIN_OFF = "rm -f /etc/scope/staging-pin"


def _train_step(start, end):
    text = RUNBOOK.read_text(encoding="utf-8")
    return text[text.index(start) : text.index(end)]


def _indented_blocks(section):
    blocks, cur = [], []
    for line in section.splitlines():
        if line.startswith("    "):
            cur.append(line[4:])
        elif cur and line.strip():
            blocks.append("\n".join(cur))
            cur = []
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _parses(block, tmp_path, name):
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash here")
    f = tmp_path / name
    f.write_text(block + "\n", encoding="utf-8")
    subprocess.run([bash, "-n", f.as_posix()], check=True)


def test_step_a_pins_staging_right_after_the_refresh_at_the_trains_sha(tmp_path):
    """TICKET-1442, rikk's review of #614, point 1: the pin is set where the train is worked."""
    step_a = _train_step("### a. Refresh staging", "### b. UAT on staging")
    pins = [b for b in _indented_blocks(step_a) if PIN_ON in b]
    assert len(pins) == 1, pins
    block = pins[0]
    assert block.lstrip().startswith("( hostname")
    assert 'stop() { echo "STOP: $1"; exit 1; }' in block
    assert block.rstrip().endswith(")")
    # after every refresh command the step gives (a refresh by hand ignores the pin)
    refreshes = [
        m.start()
        for m in re.finditer(
            r"^    (/srv/scope-staging/deploy/refresh-staging\.sh|/usr/local/sbin/refresh-staging)",
            step_a,
            re.M,
        )
    ]
    assert len(refreshes) >= 2, refreshes
    assert max(refreshes) < step_a.index(PIN_ON)
    _parses(block, tmp_path, "pin.sh")


def test_step_c_unpins_staging_after_the_tag_is_pushed(tmp_path):
    """TICKET-1442, rikk's review of #614, point 1: removed after the tag, by the founder."""
    step_c = _train_step("### c. Tag the sha", "### d. Deploy the tag")
    unpins = [b for b in _indented_blocks(step_c) if PIN_OFF in b]
    assert len(unpins) == 1, unpins
    block = unpins[0]
    assert block.lstrip().startswith("( hostname")
    assert 'stop() { echo "STOP: $1"; exit 1; }' in block
    assert step_c.index('git push origin "$TAG"') < step_c.index(PIN_OFF)
    _parses(block, tmp_path, "unpin.sh")


def test_the_pin_commands_live_only_in_steps_a_and_c_and_the_staging_section_points_there():
    """TICKET-1442, review point 1: one copy of each command, where the person works."""
    text = RUNBOOK.read_text(encoding="utf-8")
    assert text.count(PIN_ON) == 1
    assert text.count(PIN_OFF) == 1
    staging = _staging_section()
    assert PIN_ON not in staging and PIN_OFF not in staging
    assert "step a" in staging and "step c" in staging


def _morning_checks():
    """The morning-check block, as the Staging section and step b each give it."""
    step_b = _train_step("### b. UAT on staging", "### c. Tag the sha")
    found = []
    for section in (_staging_section(), step_b):
        found.append(
            [
                b
                for b in _indented_blocks(section)
                if "systemctl is-failed" in b and "journalctl" in b
            ]
        )
    return found


def test_the_morning_check_is_in_the_staging_section_and_step_b_the_same_block(tmp_path):
    """TICKET-1442, rikk's review of #614, point 2: a failed night is looked for each morning."""
    staging, step_b = _morning_checks()
    assert len(staging) == 1 and len(step_b) == 1, (staging, step_b)
    assert staging[0] == step_b[0]  # one block, two places: they cannot drift apart
    block = staging[0]
    # the train's guard (1093): step b's copy sits in the release train, and it runs systemctl
    assert block.startswith('( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }')
    assert 'stop() { echo "STOP: $1"; exit 1; }' in block
    # the two commands the review names, as it names them
    assert "systemctl status scope-staging-refresh --no-pager" in block
    assert "journalctl -u scope-staging-refresh -n 20 --no-pager" in block
    _parses(block, tmp_path, "morning.sh")
    text = _staging_section()
    assert "refresh by hand" in text[text.index("**The morning check.**") :]
    assert "systemctl --failed" not in text  # no longer the only word on a failed night


def _run_morning_check(tmp_path, *, failed):
    """The block in bash, systemctl and journalctl stubbed; is-failed answers as the unit would."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash here")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    is_failed = "0" if failed else "1"
    (stubs / "systemctl").write_text(
        f'#!/bin/sh\n[ "$1" = is-failed ] && exit {is_failed}\n'
        'echo "systemctl $*"\n[ "$1" = status ] && exit 3\nexit 0\n',  # status of an inactive unit is 3
        encoding="utf-8",
    )
    (stubs / "journalctl").write_text(
        '#!/bin/sh\necho "journal: last 20 lines"\n', encoding="utf-8"
    )
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(stubs) + os.pathsep + env["PATH"]
    f = tmp_path / "morning.sh"
    block = _morning_checks()[0][0]
    assert block.count("cd /srv/scope ||") == 1
    block = block.replace("cd /srv/scope ||", f'cd "{tmp_path.as_posix()}" ||')  # the droplet
    f.write_text(block + "\n", encoding="utf-8")
    return subprocess.run([bash, f.as_posix()], env=env, capture_output=True, text=True, timeout=60)


def test_a_failed_night_stops_the_morning_check_with_what_to_do(tmp_path):
    """Review point 2: the sentence 'a failed night is seen next morning', walked."""
    run = _run_morning_check(tmp_path, failed=True)
    assert run.returncode == 1
    assert "STOP: last night's refresh failed" in run.stdout
    assert "refresh staging by hand" in run.stdout
    assert "DONE" not in run.stdout
    assert "journal: last 20 lines" in run.stdout  # the journal is shown before the verdict


def test_a_good_or_pinned_night_passes_the_morning_check(tmp_path):
    """An inactive oneshot's status exits 3; the check must not read that as a failure."""
    run = _run_morning_check(tmp_path, failed=False)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "DONE last night's refresh did not fail" in run.stdout
    assert "STOP" not in run.stdout


def test_the_runbook_install_block_parses_and_enables_the_timer(tmp_path):
    """TICKET-1442 gate 4: the founder's one-off block, read as bash."""
    staging = _staging_section()
    blocks, cur = [], []
    for line in staging.splitlines():
        if line.startswith("    "):
            cur.append(line[4:])
        elif cur and line.strip():
            blocks.append("\n".join(cur))
            cur = []
    if cur:
        blocks.append("\n".join(cur))
    install = [b for b in blocks if "scope-staging-refresh.timer" in b and "enable" in b]
    assert len(install) == 1, install
    block = install[0]
    assert block.lstrip().startswith("( hostname")
    for needed in (
        "install -m 755 /srv/scope-staging/deploy/refresh-staging.sh /usr/local/sbin/refresh-staging",
        "systemctl daemon-reload",
        "systemctl enable --now scope-staging-refresh.timer",
        "systemctl list-timers scope-staging-refresh.timer",
    ):
        assert needed in block, needed
    assert "systemctl start scope-staging-refresh.service" not in block  # never by day
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash here")
    f = tmp_path / "install.sh"
    f.write_text(block + "\n", encoding="utf-8")
    subprocess.run([bash, "-n", f.as_posix()], check=True)
