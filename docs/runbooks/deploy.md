# Runbook — putting Scope on a server, and every deploy after

*v2, 14 November 2026. Sections 1–6 put Scope on a new box, once. **Every deploy after
that is the release train** (below, after Staging): production runs only a tag that a
person has checked on staging, never `main`, and every deploy is logged in
`docs/runbooks/deploys.md`.*

ADR-007 fixes the shape: one DigitalOcean Basic Droplet in Bangalore, under a
product-only account, Caddy and Let's Encrypt in front, systemd behind, weekly
droplet backups (ADR-007, amended 2026-11-16). Everything below follows from that.

**First run: 21 October 2026**, on the cheapest Basic droplet (512 MB, 10 GB) in
BLR1, which is comfortable for a few dozen traders. Everything below has
been done once and the corrections that run produced are folded in. Expect to
correct a line or two anyway, and commit the correction.

## Before you start

- A DigitalOcean account that holds nothing but this product.
- DNS for `scope.plusev.in` pointing at the droplet. Without it, use the
  self-signed block at the bottom of `deploy/Caddyfile` and reach the box by IP.
- Two secrets, generated on the box and never in the repository: the session key
  and the file key.

## 1. The box

Basic droplet, Bangalore (BLR1), Ubuntu LTS. Turn on **backups** when you create
it. The setting, from the droplet's Backups page:

DigitalOcean droplet backups: weekly, the four most recent kept

Read on the console on 16 Nov 2026: weekly on Wednesday, 04:00-08:00 UTC; each image
lives about 27 days, four at a time. An image is of the whole disk, `/etc/scope/`
included, so it holds the keys too: the same vendor, gone within the 30 days the
consent text promises. Scope's own nightly copies are in section 5.

    apt update && apt upgrade -y
    apt install -y git curl ufw sqlite3 s3cmd debian-keyring debian-archive-keyring apt-transport-https
    ufw allow 22 && ufw allow 80 && ufw allow 443 && ufw --force enable

`sqlite3` is not optional: `backup.sh` takes the backup with the sqlite CLI's
`.backup`, and without it `cron.daily` fails with "command not found" — a
backup that silently never happens.

`s3cmd` is not optional either: it carries each night's copy off the droplet
(section 5).

If `apt upgrade` asks about `sshd_config`, **keep the version currently
installed**. The image's SSH config is deliberately key-only; the maintainer's
version would replace it, and you would find out on the next reboot.

On a 512 MB droplet, add swap before installing anything. The app does not need
it — it runs in about 100 MB — but the install does, and an OOM-killed
`uv sync` leaves you guessing.

    fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab

Caddy, which Ubuntu ships at 2.6.2; the project's own repository is current:

    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    echo "deb [signed-by=/usr/share/keyrings/caddy-stable-archive-keyring.gpg] https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main" > /etc/apt/sources.list.d/caddy-stable.list
    apt update && apt install -y caddy

Then the user and the directories:

    adduser --system --group --home /srv/scope scope
    mkdir -p /srv/scope/data/files /etc/scope /var/backups/scope
    chown -R scope:scope /srv/scope
    chmod 700 /etc/scope

## 2. The keys

Generate both on the box, into `/etc/scope/scope.env`, mode 0600. The session
key first; the file key after step 3, because it needs the project's own
`cryptography` and a 512 MB box does not want a second Python stack installed
system-wide just to generate one string:

    SCOPE_SECRET_KEY   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
    SCOPE_FILE_KEY     python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    SCOPE_DB           sqlite:////srv/scope/data/scope.db
    SCOPE_FILES        /srv/scope/data/files
    SCOPE_PRODUCTION   1
    ADMIN_LOGIN_IDS    <login ids, comma-separated, no spaces>

`ADMIN_LOGIN_IDS` names who may open `/admin`. Unset or empty means nobody: the app
still starts and the page is a 404 for everyone. A login id on the list cannot be
taken at sign-up by anyone, because whoever held it would be an admin. So sign up
first, then add the id here and restart: a change takes effect on restart.

A team member's new account is classified the same day, so `/admin` counts traders only:
`.venv/bin/python -m services.production.api.cli --db <SCOPE_DB> classify --login-id <login id> --development-data`.

**Put the file key in the password manager before anything is uploaded.** Lose it
and every stored tradebook is unreadable — Fernet authenticates, so the app
refuses them rather than returning rubbish, which is correct and no comfort.

`SCOPE_PRODUCTION=1` makes the import path refuse an unverified broker file map
(TD-024). That is deliberate: it refuses until someone has checked the Dhan
export against Dhan's own interface.

## 3. The code

    curl -LsSf https://astral.sh/uv/install.sh | sh    # installs to /root/.local/bin
    cp /root/.local/bin/uv /usr/local/bin/uv
    git clone <repo> /srv/scope && cd /srv/scope

uv's interpreter must not live under `/root`. The service runs as `scope`,
`/root` is 0700, and the venv's `python` is a symlink into it — so the service
fails with `203/EXEC` and "Permission denied" on `.venv/bin/python`, which reads
like a problem with the venv rather than with where the interpreter went:

    mkdir -p /opt/uv/python
    UV_PYTHON_INSTALL_DIR=/opt/uv/python uv python install 3.11
    chmod -R a+rX /opt/uv
    UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-dev --no-group research
    chown -R scope:scope /srv/scope

Now the file key, from the project's own environment:

    uv run --no-sync python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

The research group is not installed on the server: it is the Bayesian stack, the
product does not import it, and leaving it out keeps the box small. Nor is the
dev group (pytest, pytest-cov, coverage, pytest-xdist, ruff): `uv sync` installs it unless told
`--no-dev`, and every server `uv run` says `--no-sync` so it does not sync it back. On a box that
already has them, the first install with `--no-dev` removes the dev packages; that is expected.

## 4. Run it

    cp deploy/scope.service /etc/systemd/system/
    systemctl daemon-reload && systemctl enable --now scope
    systemctl status scope

The market sync's timer (TICKET-998; see "Market data" below). Until Fyers is connected on the
admin page each run records "needs login" and does nothing else:

    cp deploy/scope-market.service deploy/scope-market.timer /etc/systemd/system/
    systemctl daemon-reload && systemctl enable --now scope-market.timer
    systemctl list-timers scope-market.timer

Startup takes about five seconds on the smallest droplet — the migration check
and the framework read on one shared vCPU. A `curl` fired straight after a
restart returns 502 with nothing whatever wrong; wait for "Application startup
complete" in `journalctl -u scope`.

    cp deploy/Caddyfile /etc/caddy/Caddyfile
    systemctl reload caddy

Then, as the `scope` user with the environment loaded. `/etc/scope` is 0700 and
root-owned, so root reads the file and passes it in:

    sudo -u scope env $(grep -v '^#' /etc/scope/scope.env | xargs) \
        .venv/bin/python -m services.production.api.cli init-db

Sign-up is open at the site's front door, so there is nothing to mint.

## 5. Backups and the drill

Three copies exist besides the live data, and each is gone within the 30 days the
consent text promises:

- DigitalOcean droplet backups: weekly, the four most recent kept
- Scope's own nightly copies: 29 days on the droplet and in Spaces (BLR1); the Spaces lifecycle rule deletes at 30

`deploy/backup.sh` makes the nightly copy in `/var/backups/scope`, encrypts the
database copy with the file key (the stored files are encrypted already), and uploads
both to a Spaces bucket in BLR1 under this product's account. The key is never
uploaded. Everything in `/var/backups/scope` goes once it is 29 days old, restore points
and stray copies included, and the bucket's copies go by the same clock; the bucket's
lifecycle rule is the backstop. Without the bucket's config the script
still makes the local copy, then exits non-zero.

Once, as root on the droplet. Create the bucket first (Spaces, BLR1, this account,
private) and a Spaces access key for it, then fill the `BUCKET=` line and paste:

    cd /srv/scope || exit 1
    BUCKET=
    apt install -y s3cmd
    s3cmd --configure -c /etc/scope/s3cfg
    chmod 600 /etc/scope/s3cfg
    printf 'SCOPE_SPACES=s3://%s/scope\n' "$BUCKET" > /etc/scope/spaces.env && chmod 600 /etc/scope/spaces.env
    s3cmd -c /etc/scope/s3cfg expire "s3://$BUCKET" --expiry-days=30 --expiry-prefix=scope/
    s3cmd -c /etc/scope/s3cfg getlifecycle "s3://$BUCKET"
    cp deploy/backup.sh /etc/cron.daily/scope-backup && chmod 755 /etc/cron.daily/scope-backup
    /etc/cron.daily/scope-backup
    s3cmd -c /etc/scope/s3cfg ls "s3://$BUCKET/scope/"

`s3cmd --configure` asks for the access key and secret; give `blr1.digitaloceanspaces.com`
as the endpoint and `%(bucket)s.blr1.digitaloceanspaces.com` as the bucket template, no
encryption password, HTTPS yes. Expected: `getlifecycle` shows `<Prefix>scope/</Prefix>` and `<Days>30</Days>` (the rule covers the
trader copies only; the market bars under `market/` are kept); the
backup prints "backed up to" and then "copied off the droplet"; `ls` lists
`scope-<stamp>.db.enc` and `files-<stamp>.tar.gz`. `cron.daily` runs the installed copy,
not the checkout, so every deploy re-installs a changed `backup.sh` (the release train,
step d).

Run `deploy/restore-drill.sh` by hand the first time, then monthly, alternating with
`--from-spaces`, which restores the newest copy in the bucket. It restores into `/tmp`
and decrypts one stored file with the live key — the part a database-only check
misses. It reads the key from the environment:

    cd /srv/scope || exit 1
    set -a; . /etc/scope/scope.env; set +a
    deploy/restore-drill.sh --from-spaces

## Staging

A second Scope on the same droplet, so a person can check a change before a trader
sees it: `https://staging.scope.plusev.in`, behind a browser password (founder's
password manager), on port 8001, in `/srv/scope-staging`, with its own database and
session key. It runs `main`, or any commit `main` already holds; production runs only a
tag.

**Each night (TICKET-1442).** At 02:00 India time `scope-staging-refresh.timer` runs
`/usr/local/sbin/refresh-staging` with no argument, so staging takes the newest `origin/main`
each night and testers start the day on yesterday's merges. Anything a tester left on staging
(an upload, a setting, an account the seed file does not list) is gone by morning. The run is
the same nine steps as a refresh by hand; its output is in `journalctl -u
scope-staging-refresh`. A night the droplet was down is skipped, never caught up during the day.

**The morning check.** A failed night (no backup, sqlite, `uv sync`, or the 30-minute kill,
which skips the script's own error line) leaves `scope-staging` stopped, and nothing sends word
of it off the box. So each morning, before anyone tests, the first person on staging pastes
this as root on the droplet (it is also the first thing in the release train's step b):

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      systemctl status scope-staging-refresh --no-pager
      journalctl -u scope-staging-refresh -n 20 --no-pager || stop "cannot read the nightly refresh's journal; run this as root on the droplet"
      if systemctl is-failed --quiet scope-staging-refresh; then stop "last night's refresh failed (its journal is above): refresh staging by hand before anyone tests"; fi
      echo "DONE last night's refresh did not fail"
    )

Expected: the journal ends `Staging is refreshed and running <sha> (origin/main).`, or, while a
train is pinned, `Staging is pinned (/etc/scope/staging-pin exists): the nightly refresh changed
nothing.`, then `DONE last night's refresh did not fail`. On `STOP: last night's refresh
failed`, the journal names the step: fix that, then refresh by hand (below) with no argument,
or, while a train is being tested, at the train's sha as in step a, and pin again. Staging is
already down, so nobody is mid-UAT on it. Then `systemctl reset-failed scope-staging-refresh`,
so tomorrow's check reads tomorrow's night.

**The pin.** While `/etc/scope/staging-pin` exists, the nightly run changes nothing and prints
one line saying staging is pinned. The founder creates the file in the release train's step a,
right after staging is refreshed at the train's sha, and removes it in step c, after the tag
is pushed; both blocks are in those steps, and nobody else sets or removes it.

A refresh by hand never reads the pin, so the founder's own refresh works while a train is
pinned. Before any refresh by hand, ask whether anyone is mid-UAT, as ever: it replaces
staging's data at once.

Refresh it by hand, as root:

    /srv/scope-staging/deploy/refresh-staging.sh
    /srv/scope-staging/deploy/refresh-staging.sh 09919b5

With no argument it takes `origin/main`. With one argument it takes that tag or sha
instead, which is how a train whose tag sits behind `main` is checked (TICKET-1003). A
ref that does not resolve, or that `origin/main` does not hold, is refused before the
service stops, and staging keeps running what it was running. To judge a ref and change
nothing, put `REFRESH_STAGING_CHECK_ONLY=1` before the command.

**The testers' accounts (TICKET-1263).** A refresh restores production's backup, so every
account made on staging is wiped. If `/etc/scope/staging-uat.env` exists (root, mode 600), step
6 re-creates each account in it, consented and able to sign in, and imports the upload beside
it, so a tester signs straight in after the refresh and lands on Home. The refresh prints only
how many (`2 test accounts re-seeded`, or `no test accounts re-seeded`); a failure there never
stops staging from starting and never touches production. The file's format and how to create
or change it are in the first-install notes at the top of `deploy/refresh-staging.sh`. Logins,
passwords and upload files live on the droplet only, never in the repo, a ticket or a chat.

It restores the newest backup from `/var/backups/scope` into staging, checks out the ref
it was given, starts `scope-staging`, and prints the version it runs and whether that
version was `main`. Migrations
newer than production apply at startup, as they do in production. First install is
the numbered block at the top of the script. Staging is never backed up; it is
rebuilt from production's backups on every refresh. `deploy/scope-staging.service`
can write only `/srv/scope-staging/data`.

**Installing the nightly refresh, once (the founder, as root on the droplet).** After a
refresh by hand to a `main` that holds `deploy/scope-staging-refresh.service` and
`deploy/scope-staging-refresh.timer`. Enabling the timer starts no refresh: the first runs at
the next 02:00. `deploy/scope-staging-refresh.service` can write only `/srv/scope-staging`
and a private `/tmp`, and carries no key.

    ( hostname
      cd /srv/scope-staging || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      { test -f deploy/scope-staging-refresh.service && test -f deploy/scope-staging-refresh.timer; } || stop "staging's checkout has no nightly units; refresh staging to main by hand first"
      install -m 755 /srv/scope-staging/deploy/refresh-staging.sh /usr/local/sbin/refresh-staging || stop "the kept copy was not installed"
      cp deploy/scope-staging-refresh.service deploy/scope-staging-refresh.timer /etc/systemd/system/ || stop "the units were not copied"
      systemctl daemon-reload || stop "daemon-reload failed"
      systemctl enable --now scope-staging-refresh.timer || stop "the timer was not enabled"
      systemctl list-timers scope-staging-refresh.timer --no-pager || stop "list-timers failed"
      echo "DONE nightly refresh installed on $(hostname)"
    )

Expected: `list-timers` shows `scope-staging-refresh.timer` with its NEXT run at 20:30 UTC
(02:00 IST) and `DONE nightly refresh installed`. Record that line on TICKET-1442. The
nightly run uses the kept copy, not the checkout's script: install it afresh (the `install`
line above) whenever `deploy/refresh-staging.sh` changes, and copy a changed unit the same
way, then `systemctl daemon-reload`. To stop the nightly refresh altogether: `systemctl
disable --now scope-staging-refresh.timer`.

## The release train — every deploy after the first

Eight steps, in this order, each by the person named. A block is pasted whole, after its
placeholder line (`TAG=`, `SHA=`, `PREV=`, `RP=`, right under the `cd`) is filled with
the real value; never paste one with an example value still in it. An SSH session idle for half an
hour is reset: reconnect before pasting, or the block runs on your laptop.

| Step | Who | Where |
|---|---|---|
| a. Refresh staging | the tester | droplet, root |
| b. UAT on staging | the tester (never the author of a ticket they check) | browser |
| c. Tag | **the founder only**, after a Pass is recorded | laptop |
| d. Deploy the tag | founder (or whoever the founder names) | droplet, root |
| e. Check production | same person | droplet and browser |
| f. Log it | same person | `docs/runbooks/deploys.md` |
| g. Sync the loop tracker | same person | the loop repo (`stoic97/scope-feedback-loop`) |
| h. Tell the traders | customer team | the loop tracker |

### Before a train: production against the deploy log

Paste this on **your own machine**, in a TradeIntel checkout, before step a. It reads
production's `/health` and the newest entry of `docs/runbooks/deploys.md` on `origin/main`,
and nothing else: it never connects to the droplet. If production runs something the log's
newest entry does not name, a deploy went unlogged: stop, find out what it was, and log it
before this train goes. It also says how long production has stood still and how many PRs
have merged since; past 8 days the train is overdue (production is never more than one train
behind).

    ( stop() { echo "STOP: $1"; exit 1; }
      ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || stop "run this in a TradeIntel checkout on your own machine"
      cd "$ROOT" || stop "cannot enter $ROOT"
      git fetch --quiet --tags origin || stop "git fetch failed; nothing was compared"
      LOG=$(git show origin/main:docs/runbooks/deploys.md) || stop "cannot read the deploy log on origin/main"
      LOGGED=$(printf '%s\n' "$LOG" | sed -n 's/^- \*\*Deployed:\*\* `\([^`]*\)`.*/\1/p' | head -n 1)
      WHEN=$(printf '%s\n' "$LOG" | sed -n 's/^### \([0-9][0-9-]*\) .*/\1/p' | head -n 1)
      { test -n "$LOGGED" && test -n "$WHEN"; } || stop "the deploy log's newest entry has no Deployed line or no date"
      HEALTH=$(curl -fsS --max-time 10 https://scope.plusev.in/health) || stop "could not read production's /health"
      LIVE=$(printf '%s' "$HEALTH" | sed -n 's/.*"code_version" *: *"\([^"]*\)".*/\1/p')
      test -n "$LIVE" || stop "production's /health gave no code_version"
      LIVE_SHA=$(git rev-parse --verify --quiet "$LIVE^{commit}") || stop "production runs $LIVE, which this checkout does not know"
      LOGGED_SHA=$(git rev-parse --verify --quiet "$LOGGED^{commit}") || stop "the deploy log names $LOGGED, which this checkout does not know"
      test "$LIVE_SHA" = "$LOGGED_SHA" || stop "production runs $LIVE; the deploy log's newest entry is $LOGGED - a deploy was not logged"
      DAYS=$(python3 -c 'import datetime, sys; print((datetime.date.today() - datetime.date.fromisoformat(sys.argv[1])).days)' "$WHEN") || stop "cannot count the days since $WHEN"
      BEHIND=$(git rev-list --first-parent --merges --count "$LIVE_SHA..origin/main") || stop "cannot count the merges since $LIVE"
      echo "production: $LIVE, the deploy log's newest entry ($WHEN)"
      echo "production last moved $DAYS days ago; $BEHIND PR merges on origin/main since"
      test "$DAYS" -le 8 || echo "train overdue: more than 8 days since production last moved"
      echo "DONE production against the log"
    )

Expected: two lines and `DONE production against the log`. A `STOP:` line names what to fix;
the block ends there and your shell stays open.

### a. Refresh staging at the sha the train will tag

    /srv/scope-staging/deploy/refresh-staging.sh

Expected, last lines:

    ==> 9/9 check /health through Caddy
    without the password: 401, as it must be
    from the app on :8001: {"status":"ok","code_version":"3f2a1bc"}

    Staging is refreshed and running 3f2a1bc (origin/main).

That sha is **what will be tagged**. Write it at the top of the train page. If the script
stops, it names the step; fix that before anyone tests.

A train split into two tags does not start at `main`. Give the script the first tag's
sha, and staging runs that commit and nothing newer (TICKET-1003):

    /srv/scope-staging/deploy/refresh-staging.sh 09919b5

The last line then reads `Staging is refreshed and running 09919b5 (ref 09919b5, not
main)`, and that sha is what step c tags. The ref must be a commit `origin/main` already
holds; anything else is refused before the service stops. The second tag gets its own
refresh, at its own sha, once the first train is live.

The ref is a tag or a sha (7 to 40 lower-case hex characters). `main`, `HEAD` and
`origin/main~3` are refused before the service stops, because a branch name moves.

A ref older than the script has no script in its tree, and step 4 rewrites the checkout
the script lives in. So before the first such refresh, copy the script outside the
checkout and run that copy, and run it again for the refresh back to `main`:

    install -m 755 /srv/scope-staging/deploy/refresh-staging.sh /usr/local/sbin/refresh-staging
    /usr/local/sbin/refresh-staging 09919b5

After the train is tagged, `/usr/local/sbin/refresh-staging` with no argument takes
`origin/main` again. Install the copy afresh whenever `deploy/refresh-staging.sh` changes.

**Pin staging (the founder, as root on the droplet), right after the refresh at the train's
sha.** Without the pin the 02:00 run takes `main` that night and replaces the train's staging
in the middle of UAT. A refresh by hand ignores the pin, so pin after it, never before:

    ( hostname
      cd /srv/scope-staging || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      install -m 600 -o root -g root /dev/null /etc/scope/staging-pin || stop "the pin was not created; the 02:00 run would replace this train's staging"
      test -f /etc/scope/staging-pin || stop "no file at /etc/scope/staging-pin after install"
      echo "DONE staging pinned; the nightly refresh changes nothing until step c removes the pin"
    )

Expected: the hostname, then `DONE staging pinned`. The pin stays until step c.

### b. UAT on staging

Each morning of UAT, before testing, the tester pastes the morning check (Staging section) as
root on the droplet. While the train is pinned the journal's last line says staging is pinned;
on `STOP: last night's refresh failed`, follow the Staging section before anyone tests.

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      systemctl status scope-staging-refresh --no-pager
      journalctl -u scope-staging-refresh -n 20 --no-pager || stop "cannot read the nightly refresh's journal; run this as root on the droplet"
      if systemctl is-failed --quiet scope-staging-refresh; then stop "last night's refresh failed (its journal is above): refresh staging by hand before anyone tests"; fi
      echo "DONE last night's refresh did not fail"
    )

The tester works through every ticket on the train against its gate, then the fixed pass
in `docs/runbooks/uat-smoke.md` on a phone and a laptop. Results go in the loop tracker
(feedback-loop repo: `tracker/record_verify.py`, Verify result Pass / Fail / Can't
check), on the train page (`trains/<date>.md`), and as a `uat-pass` / `uat-fail` label on
each Jira ticket. The tester's page there, `onboarding/tester.md`, is the whole station.

**A train's results, in one query.** The deployer reads them in Jira, not ticket by ticket:

    project = TICKET AND labels in (uat-pass, uat-fail) AND key in (<the train's tickets>)

A ticket the query doesn't return has no result yet, and the train is not tagged.
`labels = needs-yes` lists the drafted gates held for the founder's yes. Jira makes a label
the first time it is used, so there is nothing to set up: the first tester's Pass is what
creates `uat-pass` (ruled 21 Nov 2026, TICKET-1014). Never add `uat-pass` to test the
label: a Pass is recorded only by a tester who saw the gate true on staging.

Nothing is tagged until every ticket on the train has a result and the smoke pass is a
Pass on both devices. A Fail does not stop the train if the founder takes that ticket off
it: its fix rides the next train.

### c. Tag the sha that passed (founder only)

On the founder's laptop, in a clean clone. Tag the sha staging ran in step a, not
whatever `main` is now: `main` may have moved since the test.

    SHA=3f2a1bc; TAG=v2026.11.14; MSG="train: TICKET-..., TICKET-..."
    git fetch --quiet origin
    git merge-base --is-ancestor "$SHA" origin/main && echo "on main"
    git tag -a "$TAG" -m "$MSG" "$SHA"
    git push origin "$TAG"

Expected: `on main`, then `* [new tag]  v2026.11.14 -> v2026.11.14`. A second train the
same day is `v2026.11.14.2`. Tags are annotated and are never moved or deleted once
pushed; a wrong tag is fixed by a new one.

**Unpin staging (the founder, as root on the droplet), after the tag is pushed.** From that
night the 02:00 run takes `main` again. A train split into two tags pins again in the second
tag's own step a.

    ( hostname
      cd /srv/scope-staging || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      rm -f /etc/scope/staging-pin || stop "the pin was not removed; staging stays on this train's sha each night"
      test ! -e /etc/scope/staging-pin || stop "/etc/scope/staging-pin is still there"
      echo "DONE staging unpinned; the next 02:00 run takes origin/main"
    )

Expected: the hostname, then `DONE staging unpinned`.

### d. Deploy the tag

Every block is one `( ... )` that starts with `cd /srv/scope`, so pasted in the wrong window
it prints `STOP: not on the server` and does nothing. After each step that matters there is a
`STOP: <why>` line: the block ends there, your shell stays open, and a clean run ends in
`DONE <name>`. Fix what the line says and paste the same block again; after `systemctl stop`
(Path B and its rollback) the line also says the service is DOWN, and the block is not pasted
again until you have decided between restarting it and rolling back. First, where production is
and what the tag changes:

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      TAG=v2026.11.14
      stop() { echo "STOP: $1"; exit 1; }
      DIRTY=$(git status --short) || stop "git status failed"
      test -z "$DIRTY" || { echo "$DIRTY"; stop "the box has changes made by hand; find out who before going on"; }
      git fetch --quiet --tags origin || stop "git fetch failed; nothing was compared"
      git merge-base --is-ancestor "$TAG^{commit}" origin/main || stop "$TAG is not on origin/main; do not deploy it"
      LIVE=$(git describe --tags --exact-match 2>/dev/null || git rev-parse --short HEAD) || stop "cannot tell what is live"; echo "live: $LIVE"
      git diff --stat "$LIVE" "$TAG" -- migrations/versions deploy/ || stop "git diff failed"
      { git show "$TAG":deploy/classify_release.py > /tmp/classify_release.py 2>/dev/null && echo "classifier: from $TAG"; } || { git show origin/main:deploy/classify_release.py > /tmp/classify_release.py && echo "classifier: from origin/main ($TAG predates it)"; } || stop "CHECK DID NOT RUN - classify by hand"
      python3 /tmp/classify_release.py "$LIVE" "$TAG"
      case $? in
        0) echo "PATH A - additive or no migration" ;;
        1) echo "PATH B - destructive: stop the service BEFORE the snapshot, rollback is a DB restore" ;;
        2) echo "READ BY HAND - Path B applies unless a person has read these migrations and says otherwise" ;;
        *) stop "CHECK DID NOT RUN - classify by hand, do not assume Path A" ;;
      esac
      echo "DONE where"
    )

Expected: `git status --short` prints **nothing**. Any line there means someone changed
the box by hand: the block stops, so find out who before going on. It also refuses a tag that
is not on `origin/main`. `live:` is the previous tag (a
sha only on the first train, or after a deploy that skipped the train).

Before either path, check that no new migration sits behind the live tag's head. Like every
block here it is one `( ... )` with its own `TAG`: set it to the same tag as the block above.
It stops if `TAG` or `LIVE` comes out empty rather than checking nothing.

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      set -u
      TAG=v2026.11.14
      stop() { echo "STOP: $1"; exit 1; }
      [ -n "$TAG" ] || { echo "STOP: TAG is not set (set it to the tag in the block above)"; exit 1; }
      LIVE=$(git describe --tags --exact-match 2>/dev/null || git rev-parse --short HEAD) || stop "cannot tell what is live"
      [ -n "$LIVE" ] || { echo "STOP: LIVE is not set (cannot tell what is live)"; exit 1; }
      rev_of() { git show "$1" | grep -E "^revision = " | sed "s/.*['\"]\([^'\"]*\)['\"].*/\1/"; }
      down_of() { git show "$1" | grep -E "^down_revision = " | grep -v "= None" | sed "s/.*['\"]\([^'\"]*\)['\"].*/\1/"; }
      revs=" "; downs=" "
      for f in $(git ls-tree --name-only "$LIVE" migrations/versions/ | grep -E '/[0-9]{4}_[^/]*\.py$'); do
        revs="$revs$(rev_of "$LIVE:$f") "; downs="$downs$(down_of "$LIVE:$f") "
      done
      heads=""
      for r in $revs; do case "$downs" in *" $r "*) ;; *) heads="$heads $r" ;; esac; done
      set -- $heads
      [ $# -eq 1 ] || stop "the live tag has $# migration heads ($heads ); expected one"
      head=$1
      echo "live head: $head (the revision no other migration revises)"
      new=$(git diff --name-only --diff-filter=A "$LIVE" "$TAG" -- migrations/versions) || stop "git diff failed; nothing was checked"
      while [ -n "$new" ]; do
        next=""
        for f in $new; do [ "$(down_of "$TAG:$f")" = "$head" ] && { [ -z "$next" ] || stop "$next and $f both revise $head: two heads"; next=$f; }; done
        [ -n "$next" ] || stop "no new migration revises $head; these do not continue the live head:$(printf ' %s' $new)"
        rev=$(rev_of "$TAG:$next")
        case "$revs" in *" $rev "*) stop "$next reuses revision $rev, which the live chain already has" ;; esac
        echo "ok: $next ($rev) revises $head"
        revs="$revs$rev "; head=$rev
        new=$(printf '%s\n' $new | grep -vxF "$next" || true)
      done
      echo "DONE migration heads"
    )

Expected: the first new migration's `down_revision` is the live head, each later one's is the
one before it: `live head:` names one revision, an `ok:` line follows for each new migration, then
`DONE migration heads`. The live head is read from the chain (the revision no other migration
revises), never from the highest number: main's chain runs 0019 → 0022 → 0020 → 0021, so its head
is 0021. Each new migration must revise the head before it, and no new `revision` may already be
in the live chain. Any `STOP:` line: stop, and do not deploy the tag. Why: a migration whose revision id the live database already
counts as applied is skipped with no error, so its table never exists and the page that reads
it fails; a `down_revision` behind the live head leaves two heads, and the app refuses to start
(`alembic upgrade head` needs one). Fix it on `main` with a new tag; never edit a migration a
tag has shipped.

The first block's last line before `DONE where` decides the path: `PATH A` -> **Path A**; `PATH B` -> **Path B**; `READ BY HAND` -> a
person reads those migrations and rules, and **Path B** applies until they do;
`CHECK DID NOT RUN` is never Path A. A tag older than `deploy/classify_release.py` (train 1's) is classified with the copy on `origin/main`, and the block says so (`classifier: from origin/main`): the classifier only reads the migrations between `$LIVE` and `$TAG`, so a newer copy judges an older range the same way. A tag older than the market units skips them (`<unit>: not in <tag>, skipped`) instead of stopping after the checkout. The check reads only the `upgrade()` body of every
migration added or changed between `$LIVE` and `$TAG`: a drop that runs only on a
rollback (in `downgrade()`) does not make a release destructive, and `batch.drop_column`
counts the same as `op.drop_column`.

Production then sits on a detached HEAD at the tag. That is correct, and `git status
--short` still reports local changes, so the guard above still works. Do not "fix" it
with `git switch main`.

**Path A** (no migration, or only additive ones). Back up the live database, then deploy:

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      TAG=v2026.11.14
      stop() { echo "STOP: $1"; exit 1; }
      RP=/var/backups/scope/scope-$(date -u +%Y%m%dT%H%M%SZ).db
      sqlite3 /srv/scope/data/scope.db ".backup '$RP'" && chmod 600 "$RP" && echo "restore point: $RP" || stop "the backup failed"
      git checkout --quiet "$TAG" || stop "git checkout $TAG failed; the service was not restarted"
      UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-dev --no-group research || stop "uv sync failed"
      cmp -s deploy/scope.service /etc/systemd/system/scope.service || { cp deploy/scope.service /etc/systemd/system/ && systemctl daemon-reload && echo "unit updated"; } || stop "scope.service was not installed"
      for u in scope-market.service scope-market.timer; do [ -f deploy/$u ] || { echo "$u: not in $TAG, skipped"; continue; }; cmp -s deploy/$u /etc/systemd/system/$u || { cp deploy/$u /etc/systemd/system/ && systemctl daemon-reload && echo "$u updated"; } || stop "$u was not installed"; done
      cmp -s deploy/backup.sh /etc/cron.daily/scope-backup || { cp deploy/backup.sh /etc/cron.daily/scope-backup && chmod 755 /etc/cron.daily/scope-backup && echo "backup script updated"; } || stop "the backup script was not installed"
      chown -R scope:scope /srv/scope || stop "chown failed"
      systemctl restart scope || stop "systemctl restart scope failed"
      echo "DONE path-a"
    )

**Path B** (a migration drops or alters something). Stop first, so the snapshot is an
exact restore point; rollback for this release is that snapshot, not a checkout:

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      TAG=v2026.11.14
      stop() { echo "STOP: $1"; exit 1; }
      systemctl stop scope || stop "systemctl stop scope failed; check systemctl status scope"
      stop() { echo "STOP: $1; the service is DOWN, restart it or roll back"; exit 1; }
      sqlite3 /srv/scope/data/scope.db "PRAGMA wal_checkpoint(TRUNCATE);" || stop "wal_checkpoint failed"
      RP=/var/backups/scope/scope-$(date -u +%Y%m%dT%H%M%SZ).db
      sqlite3 /srv/scope/data/scope.db ".backup '$RP'" && chmod 600 "$RP" && echo "restore point: $RP" || stop "the backup failed"
      test "$(sqlite3 "$RP" "PRAGMA integrity_check;")" = ok || stop "integrity_check on $RP was not ok, never restore from it"; echo "integrity_check: ok"
      git checkout --quiet "$TAG" || stop "git checkout $TAG failed"
      UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-dev --no-group research || stop "uv sync failed"
      cmp -s deploy/scope.service /etc/systemd/system/scope.service || { cp deploy/scope.service /etc/systemd/system/ && systemctl daemon-reload && echo "unit updated"; } || stop "scope.service was not installed"
      for u in scope-market.service scope-market.timer; do [ -f deploy/$u ] || { echo "$u: not in $TAG, skipped"; continue; }; cmp -s deploy/$u /etc/systemd/system/$u || { cp deploy/$u /etc/systemd/system/ && systemctl daemon-reload && echo "$u updated"; } || stop "$u was not installed"; done
      cmp -s deploy/backup.sh /etc/cron.daily/scope-backup || { cp deploy/backup.sh /etc/cron.daily/scope-backup && chmod 755 /etc/cron.daily/scope-backup && echo "backup script updated"; } || stop "the backup script was not installed"
      chown -R scope:scope /srv/scope || stop "chown failed"
      systemctl start scope || stop "systemctl start scope failed"
      echo "DONE path-b"
    )

Expected (Path B): `integrity_check: ok`. If the block stops there instead, `systemctl start scope`
on the old code (`git checkout` the `live:` tag from the first block first if you already moved)
and stop the train.

Either path: a changed `scope.service`, market unit or `backup.sh` is not applied by checking
out code (`cron.daily` runs its own copy). The `cmp` lines install each only when it differs,
and say `unit updated`, `scope-market.timer updated` or `backup script updated` when they did.
The timer picks up a changed service on its next run; nothing needs restarting for it.

### e. Check production

Startup takes about five seconds; a `curl` straight after the restart can answer 502
with nothing wrong.

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      MEANT_OFF="scope-broker-sync.timer"
      LOG=$(journalctl -u scope --since "-3 min" --no-pager) || stop "journalctl failed"
      echo "$LOG" | grep -E "Application startup complete|Traceback"
      echo "$LOG" | grep -q "Application startup complete" || stop "no startup line yet; wait ten seconds and paste this block again"
      echo "$LOG" | grep -q "Traceback" && stop "a Traceback in the log; read it before anything else"
      sqlite3 /srv/scope/data/scope.db "select version_num from alembic_version;" || stop "cannot read the alembic revision"
      ls migrations/versions | sort | tail -1
      curl -s https://scope.plusev.in/health || stop "curl /health failed"; echo
      curl -s -o /dev/null -w '%{http_code}\n' https://scope.plusev.in/login || stop "curl /login failed"
      UNITS=$(git ls-tree --name-only HEAD deploy/) || stop "cannot list deploy/ at the checked-out tag"
      ASK=0
      for f in $UNITS; do
        case "$f" in *.timer) ;; *) continue ;; esac
        t=${f#deploy/}; s=${t%.timer}.service
        on=$(systemctl is-enabled "$t" 2>/dev/null); test -n "$on" || on=not-found
        act=$(systemctl is-active "$t" 2>/dev/null); test -n "$act" || act=unknown
        at=$(systemctl show -p ExecMainStartTimestamp --value "$s" 2>/dev/null)
        code=$(systemctl show -p ExecMainStatus --value "$s" 2>/dev/null)
        case "$at" in ''|n/a) last="never run" ;; *) last="last exit $code" ;; esac
        case "$on" in enabled|enabled-runtime) off= ;; *) off=yes ;; esac
        case " $MEANT_OFF " in *" $t "*) test -z "$off" || { echo "$t: $on, $act, $last - off (meant to be)"; continue; } ;; esac
        echo "$t: $on, $act, $last"
        if test "$on" = not-found; then echo "ANSWER: $t ships in this tag but is not installed"; ASK=$((ASK + 1))
        elif test -n "$off"; then echo "ANSWER: $t is installed but not enabled ($on)"; ASK=$((ASK + 1))
        elif test "$act" != active; then echo "ANSWER: $t is enabled but not active ($act), so it does not run"; ASK=$((ASK + 1)); fi
        case "$last" in "last exit 0"|"never run") ;; *) echo "ANSWER: $s exited $code on its last run; read journalctl -u $s"; ASK=$((ASK + 1)) ;; esac
      done
      test "$ASK" = 0 || stop "$ASK ANSWER line(s) above: write each in the deploy log with its answer (step f)"
      echo "DONE check"
    )

Expected: `Application startup complete` and no `Traceback`. The alembic revision matches
the newest migration file (the startup log prints no alembic lines, and `alembic current`
cannot run on its own). `/health` says `"code_version":"v2026.11.14"`, **the tag**: a sha
there means the checkout did not land on the tag. `/login` answers `200`.

Then one line per timer the tag ships, read from `deploy/` at the checked-out tag, never from a
list kept here: the timer, enabled or not (`systemctl is-enabled`), active or not
(`systemctl is-active`), and its service's last exit code, or `never run`. systemd forgets a run
when the box restarts, so `never run` means not since the box last started. For example
`scope-market.timer: enabled, active, last exit 0`, and
`scope-broker-sync.timer: disabled, inactive, never run - off (meant to be)`.

A timer that is on `MEANT_OFF` and off prints `off (meant to be)` and asks nothing; today the
list is `scope-broker-sync.timer` alone, and it changes only by a PR that says why. Any other
timer that is not installed, not enabled or not active, and any service whose last run exited
non-zero, prints a line starting `ANSWER:` (TICKET-1411). Every timer is printed first; then, if
any line starts `ANSWER:`, the block ends in one `STOP:` line instead of `DONE check`. An
`ANSWER:` line is not fixed by pasting the block again: a person answers it (enable and start the
timer, run the train's once block that installs it, or say why it stays off), and the line goes
in the deploy log with that answer (step f).

### f. Log it

Add the entry at the top of `docs/runbooks/deploys.md`, in the shape the entries there
use: tag, previous tag, time IST, who ran it, the restore point printed in step d, the
alembic revision from step e, the train's ticket ids. Open it as a one-file PR titled
`deploy: v2026.11.14`. No login ids, passwords or keys in it; the repository is public.

Two lines every entry carries (TICKET-1411):

- **Timers:** each `ANSWER:` line step e printed, word for word, with its answer; or `none`.
- **Once blocks:** each one-off block of this train, `run` or `not run`, with the reason (for
  example `not run: the units were already installed by an earlier train`); or `none on this
  train`. A once block is a section of this runbook whose heading or bold lead-in says
  "once" (`### Train 3, once: ...`, `**Production, once, after the deploy that carries it:**`).
  The train's are the ones new or changed since the previous tag. Paste this on **your own
  machine**, in a TradeIntel checkout, with `PREV=` and `TAG=` filled:

      ( stop() { echo "STOP: $1"; exit 1; }
        PREV=v2026.11.07; TAG=v2026.11.14
        ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || stop "run this in a TradeIntel checkout on your own machine"
        cd "$ROOT" || stop "cannot enter $ROOT"
        git fetch --quiet --tags origin || stop "git fetch failed; nothing was compared"
        T=$(mktemp -d) || stop "mktemp failed"
        git show "$TAG:docs/runbooks/deploy.md" > "$T/new" || stop "cannot read deploy.md at $TAG"
        git show "$PREV:docs/runbooks/deploy.md" > "$T/old" || stop "cannot read deploy.md at $PREV"
        awk -v prev="$PREV" '
          function once(s) { return (s ~ /^#/ || s ~ /^\*\*/) && tolower(s) ~ /(^|[^a-z])once([^a-z]|$)/ }
          FNR == 1 { cur = ""; f++ }
          /^#/ { match($0, /^#+/); if (cur != "" && !(bold == 0 && RLENGTH > lvl)) cur = ""; if (cur == "" && once($0)) { cur = $0; bold = 0; lvl = RLENGTH } }
          /^\*\*/ { if (cur != "" && bold) cur = ""; if (cur == "" && once($0)) { cur = $0; bold = 1 } }
          cur != "" { text[f, cur] = text[f, cur] $0 "\n"; if (f == 1 && !(cur in seen)) { seen[cur] = 1; order[++n] = cur } }
          END { k = 0; for (i = 1; i <= n; i++) if (text[1, order[i]] != text[2, order[i]]) { print "once: " order[i]; k++ }; print k " once block(s) new or changed since " prev }
        ' "$T/new" "$T/old" || stop "awk failed; nothing was listed"
        rm -rf "$T"
        echo "DONE once blocks"
      )

  Expected: one `once:` line per once block new or changed since `PREV`, a count, and
  `DONE once blocks`. Each `once:` line goes in the entry as run or not run, with the reason. A
  once section runs from its heading to the next heading at the same level or above, or from its
  bold lead-in to the next bold lead-in or heading.

### g. Sync the loop tracker

After the deploy-log entry is merged on main, in the loop repo (`stoic97/scope-feedback-loop`)
run `python tracker/sync.py`, check its counts (rows filled, merged-not-live, not merged),
then commit `tracker/scope-loop-tracker.xlsx` alone and push. The train is not finished
until that commit is pushed.

### h. Close the loop

Every ticket on the train that passed is now live. The tracker shows those rows at
*6b Verified*; the customer team tells each trader who raised one, as the loop says.

### Rollback

The previous tag is the second line of:

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      stop() { echo "STOP: $1"; exit 1; }
      git tag --sort=-creatordate | head -2; test "${PIPESTATUS[0]}" = 0 || stop "git tag failed"
      echo "DONE tags"
    )

**After Path A** (code only):

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      PREV=v2026.11.07
      stop() { echo "STOP: $1"; exit 1; }
      git checkout --quiet "$PREV" || stop "git checkout $PREV failed; the service was not restarted"
      UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-dev --no-group research || stop "uv sync failed"
      cmp -s deploy/scope.service /etc/systemd/system/scope.service || { cp deploy/scope.service /etc/systemd/system/ && systemctl daemon-reload && echo "unit updated"; } || stop "scope.service was not installed"
      cmp -s deploy/backup.sh /etc/cron.daily/scope-backup || { cp deploy/backup.sh /etc/cron.daily/scope-backup && chmod 755 /etc/cron.daily/scope-backup && echo "backup script updated"; } || stop "the backup script was not installed"
      chown -R scope:scope /srv/scope || stop "chown failed"
      systemctl restart scope || stop "systemctl restart scope failed"
      echo "DONE rollback-a"
    )

An additive migration stays applied; older code ignores the new column or table.

**After Path B** (database restore): the older code expects what the migration removed,
so the restore point goes back with it. Anything written after the snapshot (sign-ups,
uploads) is lost; say so in the log.

    ( cd /srv/scope || { echo "STOP: not on the server"; exit 1; }
      PREV=v2026.11.07; RP=/var/backups/scope/scope-20261114T093000Z.db
      stop() { echo "STOP: $1"; exit 1; }
      systemctl stop scope || stop "systemctl stop scope failed; check systemctl status scope"
      stop() { echo "STOP: $1; the service is DOWN, restart it or roll back"; exit 1; }
      cp "$RP" /srv/scope/data/scope.db && rm -f /srv/scope/data/scope.db-wal /srv/scope/data/scope.db-shm || stop "the restore point could not be copied back and the live database may be half written: copy $RP over it by hand first"
      git checkout --quiet "$PREV" || stop "git checkout $PREV failed"
      UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-dev --no-group research || stop "uv sync failed"
      cmp -s deploy/scope.service /etc/systemd/system/scope.service || { cp deploy/scope.service /etc/systemd/system/ && systemctl daemon-reload && echo "unit updated"; } || stop "scope.service was not installed"
      cmp -s deploy/backup.sh /etc/cron.daily/scope-backup || { cp deploy/backup.sh /etc/cron.daily/scope-backup && chmod 755 /etc/cron.daily/scope-backup && echo "backup script updated"; } || stop "the backup script was not installed"
      chown -R scope:scope /srv/scope || stop "chown failed"
      systemctl start scope || stop "systemctl start scope failed"
      echo "DONE rollback-b"
    )

Then step e, and a log entry for the rollback.

### Hotfixes

A bug on the 24-hour clock does not wait for the train, and does not skip staging. Its PR
merges to `main`; staging is refreshed (step a); the author **and one other person** check
it there the same day; the founder tags that sha with the day's next number
(`v2026.11.14.2`) and it deploys by step d like any train, logged by step f. No path
deploys `main` directly.

### When `deploy/Caddyfile` changes

Caddy serves production as well as staging, so its config is installed by a person, on its
own, never by `refresh-staging.sh`. Do it before the deploy window of the
train that carries the change, while production still runs the previous train: a bad file is
then found with nothing else moving. Before a train is tagged, check whether it touches the
file (`git log --oneline <last tag>..$SHA -- deploy/Caddyfile`); if it does, this comes first.

The staging block reads its user and bcrypt hash from `/etc/caddy/staging-auth.env`, which
systemd hands Caddy through `caddy.service.d/staging-auth.conf`. A plain `caddy validate` in
a root shell has neither, so it checks a different config from the one the reload loads. Load
the file first, as below. bash's `.` expands `$` and a bcrypt hash is full of them
(`$2a$14$…`), so the hash must sit in single quotes in that file (`SCOPE_STAGING_HASH='…'`);
systemd strips the quotes and reads the same value, and the block refuses anything but one
line for it, quoted and with the closing quote. If
the file or the drop-in is missing, do staging's first install (the header of
`deploy/refresh-staging.sh`) before this.

Fill `SHA=` in every block. Each block is one `( ... )`: when it stops, it prints one `STOP:`
line saying why and the rest of that block does not run, in a login shell or a shell inside one,
and your shell stays open. Fix what the line says and paste the same block again.

    ( cd /srv/scope || { echo "STOP: no /srv/scope here; is this the droplet?"; exit 1; }
      SHA=
      stop() { echo "STOP: $1"; exit 1; }
      test -n "$SHA" || stop "SHA= is empty; fill it in"
      curl -s -o /dev/null -w "production before: %{http_code}\n" https://scope.plusev.in/health
      git fetch --quiet origin || stop "git fetch failed"
      git show "$SHA:deploy/Caddyfile" > /tmp/Caddyfile.next || stop "git show failed: no deploy/Caddyfile at $SHA"
      test -s /tmp/Caddyfile.next || stop "the file fetched at $SHA is empty"
      cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.before-$SHA" || stop "the live file could not be saved"
      test -f /etc/caddy/staging-auth.env && test -f /etc/systemd/system/caddy.service.d/staging-auth.conf || stop "staging auth is missing; do staging's first install"
      echo "staging auth: present"
      test "$(grep -c SCOPE_STAGING_HASH /etc/caddy/staging-auth.env)" = 1 || stop "staging-auth.env must hold SCOPE_STAGING_HASH on exactly one line"
      grep -qx "SCOPE_STAGING_HASH='[^'][^']*'" /etc/caddy/staging-auth.env || stop "the SCOPE_STAGING_HASH line must be single-quoted, closing quote included"
      ( set -a; . /etc/caddy/staging-auth.env; set +a; caddy validate --config /tmp/Caddyfile.next --adapter caddyfile ) || stop "caddy refused /tmp/Caddyfile.next; nothing was installed"
      echo "VALID"
    )

Go on only after `staging auth: present` and `VALID`. The next block validates the same file
again right before it replaces the live one. A stop before the install leaves the live file as
it was; after it, the block puts the saved copy back, and its line says whether that worked:

    ( cd /srv/scope || { echo "STOP: no /srv/scope here; is this the droplet?"; exit 1; }
      SHA=
      stop() { echo "STOP: $1"; exit 1; }
      test -n "$SHA" || stop "SHA= is empty; fill it in"
      undo() { cp "/etc/caddy/Caddyfile.before-$SHA" /etc/caddy/Caddyfile && stop "$1; the saved copy is back"; stop "$1, and the saved copy could NOT be put back: copy it by hand"; }
      test -s /tmp/Caddyfile.next || stop "/tmp/Caddyfile.next is empty or missing; nothing was installed, run the first block again"
      git show "$SHA:deploy/Caddyfile" | diff - /tmp/Caddyfile.next > /dev/null || stop "/tmp/Caddyfile.next is not the file at $SHA; nothing was installed"
      test -s "/etc/caddy/Caddyfile.before-$SHA" || stop "no saved copy for $SHA; nothing was installed, run the first block again"
      ( set -a; . /etc/caddy/staging-auth.env; set +a; caddy validate --config /tmp/Caddyfile.next --adapter caddyfile ) || stop "caddy refused /tmp/Caddyfile.next; nothing was installed"
      install -m 644 /tmp/Caddyfile.next /etc/caddy/Caddyfile || undo "the install failed"
      diff /tmp/Caddyfile.next /etc/caddy/Caddyfile > /dev/null || undo "the live file is not the file at $SHA"
      echo "matches $SHA"
      ( set -a; . /etc/caddy/staging-auth.env; set +a; caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile ) && systemctl reload caddy || undo "caddy refused the installed file or its reload"
      sleep 2
      curl -s -o /dev/null -w "production after: %{http_code}\n" https://scope.plusev.in/health
      curl -s -o /dev/null -w "staging without the password: %{http_code}\n" https://staging.scope.plusev.in/health
    )

Expected: `matches <sha>`, `production after:` the same as `production before:` (200), and
staging without the password `401`, so the staging block and its `basic_auth` survived. If
production answers anything else, put the old file back at once:

    ( cd /srv/scope || { echo "STOP: no /srv/scope here; is this the droplet?"; exit 1; }
      SHA=
      stop() { echo "STOP: $1"; exit 1; }
      test -n "$SHA" || stop "SHA= is empty; fill it in"
      test -s "/etc/caddy/Caddyfile.before-$SHA" || stop "no saved copy for $SHA"
      cp "/etc/caddy/Caddyfile.before-$SHA" /etc/caddy/Caddyfile || stop "the saved copy could not be put back"
      systemctl reload caddy || stop "the saved copy is back but caddy did not reload"
    )

Log it at the top of `docs/runbooks/deploys.md`: the time, who did it, the sha, and the
before and after codes.

### Tokens out of Caddy's log

A reset link carries its token after `#`, which a browser never sends, so Caddy never sees it.
A link with `?token=` (typed by hand, or the recovery email's confirm link) would still reach
Caddy's log, so both site blocks in `deploy/Caddyfile` log through a filter that deletes the
`token` query parameter. The line, inside each block's `log { ... }`, in place of
`format console`:

    format filter {
        wrap console
        fields {
            request>uri query {
                delete token
            }
        }
    }

It is a `deploy/Caddyfile` change, so it is installed by the two blocks above, before the train
that carries it. Then prove it on the box: one request each with a made-up token, and the made-up
token must not be in either log (both counts `0`; staging answers `401` without its password,
and the line is written all the same):

    ( curl -s -o /dev/null -w "production: %{http_code}\n" "https://scope.plusev.in/password/reset?token=caddy-log-check"
      curl -s -o /dev/null -w "staging: %{http_code}\n" "https://staging.scope.plusev.in/password/reset?token=caddy-log-check"
      sleep 2
      echo "production lines with it: $(grep -c caddy-log-check /var/log/caddy/scope.log)"
      echo "staging lines with it: $(grep -c caddy-log-check /var/log/caddy/scope-staging.log)"
    )

Record on the ticket the line installed and the two counts, never a real token. uvicorn's own
access line for the reset and confirm paths is written without its query string by the app
itself (`request_log.DropSecretQueries`), so nothing changes in the service files.

## Market data (TICKET-998)

Bars for the bar-based figures live in `/srv/scope/data/market`, one gzip file per trading day
(the layout and the day writer are in `docs/runbooks/price-series.md`). The sync keeps them
current; nobody's laptop does.

**The founder's steps, once:**

1. Add the Fyers app's keys to `/etc/scope/scope.env` (root-owned, 0600; never in the
   repository): `FYERS_APP_ID`, `FYERS_SECRET_KEY`, and `FYERS_REDIRECT_URI`, the address the app
   is registered with in the Fyers dashboard. Then `systemctl restart scope`.
2. For one click, register an app whose redirect is `https://scope.plusev.in/admin/fyers/callback`
   (a second app in the Fyers dashboard, or the existing one's redirect changed) and use its keys
   above. With the existing app, whose redirect lands on google.com, it still works: the card
   says to paste the address bar.
3. Seed the series from the laptop that holds them, as `docs/runbooks/price-series.md` says
   (split with `scripts/split_series_by_day.py`, then `scp -r` the folder up).
4. Each trading morning after 06:00, the founder opens `/admin`, **Market data**, and connects
   Fyers on his own Fyers account; nobody else uses his sign-in (ruling of 24 Dec 2026,
   TICKET-1412). The day's login ends at 06:00 the next day. It cannot place orders: the app (made
   23 Dec 2026) has Profile details, Transaction info, Historical data, and Quotes and market data,
   and order placement is not granted. TICKET-1440 will replace this daily sign-in: the server
   renews the token itself from Fyers' 15-day refresh token.

**What runs:** `scope-market.timer` starts `scope-market.service` every ten minutes and at 00:15
IST. Each run adds every finished session after the last day held (never today's), fetches the
stock days traders asked for, records the run, and exits, at nice 10, half a CPU and 200 MB at
most. `journalctl -u scope-market` shows counts, dates and reasons only. The card on `/admin` shows
the last day held per series, days behind, the last run, the stock days waiting, and the login.

**Staging** gets no Fyers keys: its card says "not set up on this server", it never syncs, and it
reads production's folder read only (`SCOPE_MARKET_DIR` in `deploy/staging.env.example`). Don't
install the market units for staging.

### Train 3, once: market data before the restart

Train 3 is the first deploy that needs more than a checkout and a restart. Paste these blocks
as root, one at a time and in this order, after step c has a tag and before step d's Path A or
Path B restarts production. Each block runs in a subshell that stops at the first failing line
and prints `STOPPED`; when it does, fix that and paste the same block again before going on.
No block holds a key's value, and none reads an env file with `.` or `source`: a `$` inside a
value would be expanded (the lesson of the caddy install).

**1. Staging first.** Staging holds no Fyers keys and reads production's market folder read
only. Check that before production changes:

    cd /srv/scope || exit 1
    ( set -eu
      grep -qx 'SCOPE_MARKET_DIR=/srv/scope/data/market' /etc/scope/staging.env || { echo "STOP: staging.env has no SCOPE_MARKET_DIR (deploy/staging.env.example)"; exit 1; }
      if grep -qE '^FYERS_' /etc/scope/staging.env; then echo "STOP: staging must hold no Fyers keys"; exit 1; fi
      echo "staging: reads the market folder read only, holds no keys"
    ) || echo "STOPPED: fix the line above before going on"

Then open a market page on staging: before the folder below exists it shows its no-data state
and no error (TICKET-1077, line 4).

**2. The three Fyers settings.** This block adds each name with a placeholder, never a value:

    cd /srv/scope || exit 1
    ( set -eu
      for k in FYERS_APP_ID FYERS_SECRET_KEY FYERS_REDIRECT_URI; do
        grep -qE "^$k=" /etc/scope/scope.env || printf '%s=<%s>\n' "$k" "$k" >> /etc/scope/scope.env
      done
      chown root:root /etc/scope/scope.env && chmod 600 /etc/scope/scope.env
      grep -cE '^FYERS_' /etc/scope/scope.env
    ) || echo "STOPPED: fix the line above before going on"

Now open `/etc/scope/scope.env` in an editor (`nano /etc/scope/scope.env`) and replace each
`<...>` with the value from the Fyers dashboard. Type the values into the editor, never into the
shell, so none lands in its history. Then check, without printing a value:

    cd /srv/scope || exit 1
    ( set -eu
      for k in FYERS_APP_ID FYERS_SECRET_KEY FYERS_REDIRECT_URI; do
        line=$(grep -E "^$k=" /etc/scope/scope.env) || { echo "STOP: $k missing"; exit 1; }
        case "${line#*=}" in ''|'<'*) echo "STOP: $k still a placeholder"; exit 1;; esac
        echo "$k set"
      done
      [ "$(stat -c '%U %a' /etc/scope/scope.env)" = "root 600" ] || { echo "STOP: scope.env must be root, 600"; exit 1; }
    ) || echo "STOPPED: fix the line above before going on"

**3. The bucket's lifecycle rule, scoped to `scope/`.** The market bars get one copy off the
droplet, in the same Spaces bucket the nightly backups use, under the `market/` prefix beside
`scope/` (ruling of 24 Nov). Fyers serves bars by contract, and an expired contract is an invalid
symbol to it (`services/shared/market/fyers_history.py`), so once a day is lost on the droplet,
Scope cannot fetch it again. The 30-day rule set in section 5 covers the whole bucket; it must
cover only `scope/`, where every trader copy lives, or it would delete the market copies too:

    cd /srv/scope || exit 1
    ( set -eu
      SPACES=$(grep -E '^SCOPE_SPACES=' /etc/scope/spaces.env | cut -d= -f2-)
      BUCKET=${SPACES%/scope}
      [ -n "$SPACES" ] && [ "$BUCKET" != "$SPACES" ] || { echo "STOP: SCOPE_SPACES must end in /scope"; exit 1; }
      s3cmd -c /etc/scope/s3cfg expire "$BUCKET" --expiry-days=30 --expiry-prefix=scope/
      s3cmd -c /etc/scope/s3cfg getlifecycle "$BUCKET"
    ) || echo "STOPPED: fix the line above before going on"

Expected: `getlifecycle` shows `<Prefix>scope/</Prefix>` and `<Days>30</Days>`. Without the
`<Prefix>` line the rule still covers the whole bucket: stop the train, because the first
market copy would expire at 30 days. The trader copies keep their 30 days either way.

**4. The market folder**, owned by the app's user. Seed it afterwards as `docs/runbooks/price-series.md` says:

    cd /srv/scope || exit 1
    ( set -eu
      install -d -o scope -g scope -m 0750 /srv/scope/data/market
      stat -c '%U:%G %a %n' /srv/scope/data/market
    ) || echo "STOPPED: fix the line above before going on"

**5. The two units, from the tag**, enabled but not started: the live code before the restart
may not know the sync. Fill `TAG=` with step c's tag:

    cd /srv/scope || exit 1
    TAG=
    ( set -eu
      [ -n "$TAG" ] || { echo "STOP: fill TAG= with the tag from step c"; exit 1; }
      for u in scope-market.service scope-market.timer; do
        git show "$TAG:deploy/$u" > "/etc/systemd/system/$u"
      done
      systemctl daemon-reload
      systemctl enable scope-market.timer
      systemctl is-enabled scope-market.timer
    ) || echo "STOPPED: fix the line above before going on"

Then step d as usual (its `cmp` lines find the units already in place). **6. After step d's
restart**, start the timer and see its next run:

    cd /srv/scope || exit 1
    ( set -eu
      systemctl start scope-market.timer
      systemctl is-active scope-market.timer
      systemctl list-timers scope-market.timer --no-pager
    ) || echo "STOPPED: fix the line above before going on"

Expected: `active`, and a next run within ten minutes. The next night's backup prints
`market bars copied to s3://<bucket>/market/`; step e's checks still apply.

## 6. Before the first partner uploads

The release gate, PRD section 10. None of it is optional and none of it is code:

1. Re-read `docs/runbooks/data-flow-map.md` against the running box, and remove
   its "not yet verified on a running server" line once it has been.
2. Confirm nothing external is reached: no analytics, no error reporter, no
   outbound client. The repository has none; check the box has none either.
3. Delete a fixture account on the server through the page. Confirm the file is
   gone from `/srv/scope/data/files` and the rows from the database, then note
   the date the last backup holding it ages out, and check it on that date.
4. Have someone who did not write it read the consent text, then set
   `reviewed=True` and bump the version in
   `services/production/accounts/consent.py`. **Until that happens the app
   refuses real accounts on purpose** — a real account reaching `/consent` gets
   the "not open yet" page, by design.

## When uploads are refused

The caps are in `services/production/journal/constants.py`, each with its argument.

- **A trader says uploads are refused for storage:** the disk has passed
  `UPLOADS_REFUSED_AT_DISK_PERCENT`. Nothing alerts on this. It's only in the log:
  `journalctl -u scope | grep "uploads refused"`, and `df -h /srv/scope`.
- **Someone can't sign up behind a shared connection:** the count is in memory, so
  `systemctl restart scope` clears it.

## Broker sync (TICKET-1338)

After each trading day Scope fetches every live broker connection, with nobody signed in, with
the same run as Sync now (`routes_broker_account.SYNC`, else the Syncing page's
`connect_sync.FLOWS`). `scope-broker-sync.timer` starts `scope-broker-sync.service` at 16:00 and at
23:30 IST, Monday to Friday; each run is `cli broker-sync`, one connection at a time, then it exits, at nice 10,
half a CPU and 300 MB at most.

**What a run does.** It runs on every weekday (Monday to Friday, India time). It reads the
exchange calendar the repo keeps (`services/shared/market/exchange_closures.yaml`, NSE's days: the
equity and F&O session the job runs after). On a weekend, or a weekday the calendar knows NSE was
shut, it prints `not a trading day` and fetches nothing. On a weekday the calendar has no data for
it prints `calendar has no data for <day>; syncing anyway` and runs as usual, so a calendar that
runs out never stops the sync; only the missed-day record (below) waits for the calendar. A repo
test (`tests/unit/repo/test_exchange_calendar_ahead.py`) fails from 1 November if the next year's
NSE, BSE or MCX holidays are not in the yaml. On each day it runs, for each connection:

- a trader whose broker consent is not a grant on the version in force that says Scope fetches
  after each trading day (v4, `after_close`) is skipped, and nothing of his is touched. **Until v4
  is switched on (made the text in force, reviewed), that is every trader: the job runs and
  fetches for nobody;**
- a key that has ended is never sent to the broker: Scope's copy is deleted
  (`broker_connection.lapse`, as a visit does) and he is asked to reconnect, and for a broker that
  gives only the day's trades (Zerodha) the day is recorded as missed (`broker_app.missed_days`,
  migration 0046), on a day the calendar knows NSE traded (never on a day it has no data for);
- otherwise Sync now's run goes; a failure is kept on the connection by its kind
  (`note_sync_failed`, so his accounts list says "Sync failed") and tried again only at the next
  run.

`journalctl -u scope-broker-sync` shows one line per connection (trader id, broker, outcome,
reason) and a count. Never a key, a token, a secret or an account number.

**Production, once, after the deploy that carries it:**

    cd /srv/scope || exit 1
    ( set -eu
      for u in scope-broker-sync.service scope-broker-sync.timer; do
        cp "deploy/$u" "/etc/systemd/system/$u"
      done
      systemctl daemon-reload
      systemctl enable --now scope-broker-sync.timer
      systemctl is-active scope-broker-sync.timer
      systemctl list-timers scope-broker-sync.timer --no-pager
    ) || echo "STOPPED: fix the line above before going on"

Expected: `active`, and the next run at 16:00 or 23:30 IST. After that run,
`journalctl -u scope-broker-sync -n 50 --no-pager` ends with `broker-sync: <day>:` and the counts.

**Staging: never install these units there.** A refresh restores production's database and
staging shares production's file key, so a staging timer would fetch real traders' trades a second
time. Gate 2's check (one Dhan connection synced at the scheduled time with nobody signed in) runs
one named account on staging, from a transient timer that is gone after it fires. Set `WHO=` to
the founder's own staging login id, and `AT=` to a time a few minutes ahead, in India time:

    cd /srv/scope-staging || exit 1
    WHO=
    AT=
    ( set -eu
      [ -n "$WHO" ] && [ -n "$AT" ] || { echo "STOP: fill WHO= and AT="; exit 1; }
      systemd-run --unit scope-broker-sync-check --uid scope --gid scope \
        --on-calendar "*-*-* $AT:00 Asia/Kolkata" --timer-property=RemainAfterElapse=no \
        --property EnvironmentFile=/etc/scope/staging.env \
        --property WorkingDirectory=/srv/scope-staging \
        /srv/scope-staging/.venv/bin/python -m services.production.api.cli broker-sync \
        --login-id "$WHO"
      systemctl list-timers scope-broker-sync-check --no-pager
    ) || echo "STOPPED: fix the line above before going on"

Sign out everywhere before `AT=`. After it fires, `journalctl -u scope-broker-sync-check --no-pager`
shows `dhan done` for that one connection (once v4 is switched on; before that, `dhan skipped
(consent)`), and his header chip on staging shows the new
"Fetched" time. The transient timer removes itself once it has run.

## What this does not cover

Postgres (ADR-005, Phase 1), a second app process, log shipping, uptime
monitoring. Each is additive; none is needed for a handful of traders.
