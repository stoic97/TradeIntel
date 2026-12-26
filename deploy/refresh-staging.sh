#!/usr/bin/env bash
# Refresh staging: yesterday's production data on main, or on any commit main already
# holds (TICKET-948; the ref argument is TICKET-1003).
#
# Run as root on the droplet by whoever is about to run UAT. With no argument it takes
# origin/main, exactly as it always has:
#     /srv/scope-staging/deploy/refresh-staging.sh
# With one argument it takes that tag or sha instead, so a train can be checked on the
# very commit it will be tagged at:
#     /srv/scope-staging/deploy/refresh-staging.sh 09919b5
# The ref must be a commit origin/main already holds; anything else is refused before
# the service stops, and staging keeps running what it was running. To judge a ref and
# change nothing: REFRESH_STAGING_CHECK_ONLY=1 before the command.
# It prints each step and ends with the version staging now runs. On any failure it
# stops, names the step, and exits non-zero.
#
# Each night at 02:00 India time the scope-staging-refresh units in this folder run the
# kept copy, /usr/local/sbin/refresh-staging, with no argument (TICKET-1442, which
# reverses 1003's "no automatic refresh"). Only that run carries
# REFRESH_STAGING_NIGHTLY=1, and while /etc/scope/staging-pin exists it changes nothing
# and prints one line saying staging is pinned. The founder creates the pin when he pins
# a train and removes it after the tag. A refresh by hand never reads the pin; before
# one, still ask whether anyone is mid-UAT, because it replaces staging's data at once.
#
# Staging is disposable and is NEVER backed up. /etc/cron.daily/scope-backup backs up
# production only. This script reads production's backups in /var/backups/scope and
# writes nowhere outside /srv/scope-staging.
#
# FIRST INSTALL, once, as root (in this order):
#  1. git clone https://github.com/stoic97/TradeIntel.git /srv/scope-staging
#  2. mkdir -p /srv/scope-staging/data/files
#  3. install -m 600 -o root -g root /dev/null /etc/scope/staging.env
#     and fill it as deploy/staging.env.example says (its own SCOPE_SECRET_KEY; the
#     same SCOPE_FILE_KEY and ADMIN_LOGIN_IDS as production; SCOPE_PRODUCTION=1).
#  4. cp /srv/scope-staging/deploy/scope-staging.service /etc/systemd/system/
#     systemctl daemon-reload && systemctl enable scope-staging
#  5. The browser password for staging. The founder picks it and keeps it in the
#     password manager; only its hash reaches the box:
#       caddy hash-password            # prompts twice, prints the hash
#       mkdir -p /etc/systemd/system/caddy.service.d
#       install -m 600 -o root -g root /dev/null /etc/caddy/staging-auth.env
#       # write two lines into it:  SCOPE_STAGING_USER=<user>   SCOPE_STAGING_HASH='<hash>'
#       # (the hash in single quotes: bash's . would expand the $ in it; systemd strips the quotes)
#       printf '[Service]\nEnvironmentFile=/etc/caddy/staging-auth.env\n' \
#           > /etc/systemd/system/caddy.service.d/staging-auth.conf
#       systemctl daemon-reload && systemctl restart caddy
#  6. DNS: an A record staging.scope.plusev.in -> the droplet's address (founder, at the
#     registrar). Wait until `dig +short staging.scope.plusev.in` answers it.
#  7. cp /srv/scope-staging/deploy/Caddyfile /etc/caddy/Caddyfile
#     ( set -a; . /etc/caddy/staging-auth.env; set +a; caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile ) && systemctl reload caddy
#     (the staging block reads its user and hash from that file, as systemd hands them to Caddy)
#     Let's Encrypt issues the certificate on this first reload.
#  8. Optional: the UAT test accounts (TICKET-1263). A refresh restores production's backup, which
#     wipes every account made on staging, so the testers' accounts and uploads are listed in a
#     root-only seed file and the refresh re-creates them (each consented, able to sign in, its
#     upload imported). To create it, and again to change it:
#       install -m 600 -o root -g root /dev/null /etc/scope/staging-uat.env   # first time only
#       # one account a line, written with an editor, never pasted into a chat, ticket or repo:
#       #   login_id|password|/path/to/upload
#       # the password may hold any character, even |; the upload is a tradebook file kept on
#       # the droplet (say /etc/scope/uat/<code>.csv, mode 600, root); # starts a comment.
#     To change an account or its upload, edit its line (or the file it names) and refresh; to
#     drop one, delete its line. A password is changed by editing the line, never by hand in
#     the app: the next refresh puts the line's password back. A login id the restored backup
#     already holds is left alone and reported. A seed file others can read is not used. With
#     no file the refresh succeeds and prints "no test accounts re-seeded"; it prints only how
#     many accounts it made, never a login, a password or a file name.
#  9. Run this script.
# 10. The nightly refresh (TICKET-1442): the install block in docs/runbooks/deploy.md,
#     section Staging. Install the kept copy afresh whenever this file changes.
set -Eeuo pipefail
shopt -s nullglob

# Step 4 rewrites this file (it lives in the checkout it refreshes), and bash reads a
# script as it runs. So run from a copy.
if [ -z "${REFRESH_STAGING_COPY:-}" ]; then
    copy="$(mktemp)"
    cp "$0" "$copy"
    REFRESH_STAGING_COPY="$copy" exec bash "$copy" "$@"
fi
trap 'rm -f "$REFRESH_STAGING_COPY"' EXIT

STAGING=/srv/scope-staging
DATA="$STAGING/data"
BACKUPS=/var/backups/scope
SERVICE=scope-staging
HOST=staging.scope.plusev.in
PORT=8001
STARTUP_SECONDS=90
REF="${1:-origin/main}"   # a tag or sha origin/main holds, or origin/main (TICKET-1003)
UAT_SEED="${REFRESH_STAGING_UAT_SEED:-/etc/scope/staging-uat.env}"   # TICKET-1263, root-only
STAGING_ENV="${REFRESH_STAGING_ENV:-/etc/scope/staging.env}"
PIN="${REFRESH_STAGING_PIN:-/etc/scope/staging-pin}"   # TICKET-1442, the founder's

# TICKET-1442: the nightly run (its unit sets REFRESH_STAGING_NIGHTLY=1) leaves a pinned
# staging alone, before it fetches or stops anything. A refresh by hand skips this.
if [ -n "${REFRESH_STAGING_NIGHTLY:-}" ] && [ -e "$PIN" ]; then
    echo "Staging is pinned ($PIN exists): the nightly refresh changed nothing."
    exit 0
fi

STEP="checking it runs as root"
trap 'echo "FAILED at step: $STEP" >&2; exit 1' ERR
step() { STEP="$1"; echo; echo "==> $1"; }
fail() { echo "$1" >&2; false; }

[ "$(id -u)" -eq 0 ] || fail "Run as root."
[ -d "$STAGING/.git" ] || fail "$STAGING is not a checkout; see FIRST INSTALL at the top of this file."

# TICKET-1003: judge the ref before anything stops, so a typo costs nothing. No step
# number: this runs before 1/9, and a failure here is named by the ERR trap above.
STEP="checking the ref"
git -c safe.directory="$STAGING" -C "$STAGING" fetch --quiet --tags --prune origin
# A branch name moves, so only a tag or a sha is taken as an argument (no argument means
# origin/main, as ever). Judged here, after the tags are fetched and before anything stops.
if [ -n "${1:-}" ] && ! git -c safe.directory="$STAGING" -C "$STAGING" show-ref --verify --quiet "refs/tags/$REF"         && ! [[ "$REF" =~ ^[0-9a-f]{7,40}$ ]]; then
    fail "$REF is neither a tag nor a sha (7 to 40 lower-case hex characters); a branch name or HEAD would move. Nothing was stopped."
fi
REF_SHA="$(git -c safe.directory="$STAGING" -C "$STAGING" rev-parse --verify --quiet "$REF^{commit}" || true)"
[ -n "$REF_SHA" ] || fail "$REF does not resolve to a commit in $STAGING. Nothing was stopped."
git -c safe.directory="$STAGING" -C "$STAGING" merge-base --is-ancestor "$REF_SHA" origin/main \
    || fail "$REF ($REF_SHA) is not on origin/main, so staging will not run it. Nothing was stopped."
echo "$REF is ${REF_SHA:0:7}, and origin/main holds it"
if [ -n "${REFRESH_STAGING_CHECK_ONLY:-}" ]; then
    echo "REFRESH_STAGING_CHECK_ONLY was set: the ref is good and nothing was changed."
    exit 0
fi

step "1/9 stop $SERVICE"
systemctl stop "$SERVICE"
echo "stopped"

step "2/9 restore the newest database backup"
dbs=("$BACKUPS"/scope-*.db)
[ ${#dbs[@]} -gt 0 ] || fail "No $BACKUPS/scope-*.db to restore."
db="${dbs[-1]}"   # names carry a UTC stamp, so the last in sort order is the newest
rm -f "$DATA/scope.db" "$DATA/scope.db-wal" "$DATA/scope.db-shm"
sqlite3 "$DATA/scope.db" ".restore '$db'"
[ "$(sqlite3 "$DATA/scope.db" 'PRAGMA integrity_check;')" = "ok" ] || fail "integrity_check failed on the restored copy."
echo "restored $db"
echo "schema: $(sqlite3 "$DATA/scope.db" 'select version_num from alembic_version;')"

step "3/9 restore the newest file store"
tars=("$BACKUPS"/files-*.tar.gz)
[ ${#tars[@]} -gt 0 ] || fail "No $BACKUPS/files-*.tar.gz to restore."
tarball="${tars[-1]}"
rm -rf "$DATA/files"
tar -xzf "$tarball" -C "$DATA"   # the archive holds files/, as backup.sh writes it
[ -d "$DATA/files" ] || fail "$tarball held no files/ directory."
echo "restored $tarball ($(find "$DATA/files" -type f | wc -l) files)"

step "4/9 check out $REF"
git -c safe.directory="$STAGING" -C "$STAGING" fetch --quiet --tags origin
git -c safe.directory="$STAGING" -C "$STAGING" checkout --quiet --force --detach "$REF_SHA"
echo "at $(git -c safe.directory="$STAGING" -C "$STAGING" log -1 --format='%h %s')"

step "5/9 install dependencies"
(cd "$STAGING" && UV_PYTHON_INSTALL_DIR=/opt/uv/python uv sync --frozen --no-dev --no-group research)

step "6/9 re-seed the UAT test accounts, then hand the checkout to the scope user"
# TICKET-1263. Staging is rebuilt from production's backup, so the accounts the testers made
# on staging are gone; the root-only seed file lists them and this makes them again. It runs
# as root, because only root can read the seed file, BEFORE the chown below (so the database
# and files it writes end up the scope user's) and BEFORE the service starts (so nothing else
# has the database open). The sourced file only supplies the file key; the database and the
# file store are named here, so whatever staging.env says, production cannot be reached.
# It prints only how many accounts it made. A failure of any kind prints one line and the
# refresh goes on: staging must start, with or without its test accounts.
reseed_uat() {
    (
        set -a; . "$STAGING_ENV"; set +a
        export SCOPE_DB="sqlite:///$DATA/scope.db" SCOPE_FILES="$DATA/files"
        cd "$STAGING"
        UV_PYTHON_INSTALL_DIR=/opt/uv/python uv run --no-sync python -m services.production.api.cli \
            --db "$SCOPE_DB" reseed-uat --file "$UAT_SEED"
    )
}
if [ ! -f "$UAT_SEED" ]; then
    echo "no test accounts re-seeded"
elif seeded="$(reseed_uat 2>/dev/null)"; then
    echo "$seeded"
else   # its own words are not shown: a failure before the command runs could name a key
    echo "no test accounts re-seeded: the re-seed failed, and staging starts without them"
fi
chown -R scope:scope "$STAGING"
echo "done"

step "7/9 start $SERVICE"
since="$(date '+%Y-%m-%d %H:%M:%S')"
systemctl start "$SERVICE"
echo "started"

step "8/9 wait for Application startup complete"
started_up() {   # the log first, then grep: grep -q quitting early must not fail a pipe
    local log
    log="$(journalctl -u "$SERVICE" --since "$since" --no-pager -q)"
    grep -q "Application startup complete" <<<"$log"
}
for _ in $(seq "$STARTUP_SECONDS"); do
    started_up && break
    sleep 1
done
started_up || fail "No 'Application startup complete' within ${STARTUP_SECONDS}s. Read: journalctl -u $SERVICE --since '$since'"
echo "up (migrations newer than production applied at startup, as in production)"

step "9/9 check /health through Caddy"
code="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$HOST:443:127.0.0.1" "https://$HOST/health")"
[ "$code" = "401" ] || fail "https://$HOST/health without the password answered $code, not 401."
echo "without the password: 401, as it must be"
if [ -n "${STAGING_AUTH:-}" ]; then   # user:password, if the person running this has it to hand
    body="$(curl -sf -u "$STAGING_AUTH" --resolve "$HOST:443:127.0.0.1" "https://$HOST/health")"
    echo "through Caddy with the password: $body"
else
    body="$(curl -sf "http://127.0.0.1:$PORT/health")"
    echo "from the app on :$PORT: $body"
fi
version="$(printf '%s' "$body" | grep -o '"code_version": *"[^"]*"' | sed 's/.*"\([^"]*\)"$/\1/' || true)"
[ -n "$version" ] || fail "/health carried no code_version."

echo
if [ "$REF" = "origin/main" ]; then
    echo "Staging is refreshed and running $version (origin/main)."
else
    echo "Staging is refreshed and running $version (ref $REF, not main)."
fi
echo "Write that version at the top of the train page."
