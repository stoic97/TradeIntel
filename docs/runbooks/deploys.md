# Production deploys — scope.plusev.in

*Newest first. One entry per production deploy, added after every train is checked
(`deploy.md`, step f). Login ids, passwords and keys never go here: the repository is
public. From the first train on, every deploy is a tag; a sha in "Deployed" means a deploy
that skipped the train.*

Each entry: **Deployed** (tag) · **Previous** · **When** (IST) · **Run by** · **Restore point** ·
**Schema** (alembic revision after) · **Train** (ticket ids) · **Timers** (each `ANSWER:` line
step e printed, with its answer, or none) · **Once blocks** (each one-off block of the train,
run or not run, with the reason; `deploy.md`, step f, lists them) · what happened, if anything
did · **Shipped knowingly** · **First-timer pass**.

From TICKET-1450 on, an entry is complete only with its **First-timer pass** line, written
`First-timer pass: who, device, Pass or Fail, time`: who is a person's name, never a login id.
Each **Shipped knowingly** item names an owner and a fix-by date, as
`what was shipped — owner: name, fix by: YYYY-MM-DD`; write `none` when nothing was. Entries
older than this are left as they were written; the items in them still open are gathered in
"Still open, shipped knowingly" below, each with an owner and a fix-by date. A new entry's open
items are added to that list too, and an item moves to **Closed** once its fix is live.

## Still open, shipped knowingly

The founder reads this list before his go on the next tag (`deploy.md`, "Before a train").
Gathered on 30 Dec 2026 from the entries below; owners and dates from rikk, 30 Dec.

- 19 Dec, `v2026.12.19`: `SCOPE_MARKET_DIR` is not set on production, so the minute bars are
  missing; 1409 seeds them, and Pawan deploys it — owner: Vishal, fix by: 2027-01-01
- 16 Dec, `v2026.12.16`: 899 needs minute bars, which wait on 1409 — owner: Vishal, fix by: 2027-01-01
- 16 Dec, `v2026.12.16`: 1161 and 1162 need minute bars, which wait on 1409 — owner: rikk, fix by: 2027-01-01
- 16 Dec, `v2026.12.16`: the iPhone half of 1210; it closes at the first First-timer pass after
  the next production deploy — owner: rikk, fix by: 2027-01-01
- 16 Dec, `v2026.12.16`: 912 gate 5, charges checked against a real contract note, which has
  been shared; 912's UAT Fail, shipped on 30 Nov, folds into this — owner: Vishal, fix by: 2027-01-01
- 16 Dec, `v2026.12.16`: the broker connector stays behind `require_reviewed`; switching it on
  waits for consent v4 — owner: rikk, fix by: 2027-01-01

**Closed:** 1137, shipped on 10 Dec with its gate 1 unmet, fixed as 1166 in train 4 · 1103,
shipped on 26 Nov, fixed and live in `v2026.12.16` · 1108, shipped on
30 Nov not built: Pawan ruled on 28 Nov to keep the 30-day admin session, so 1501 closes as
not building · train 4's "accepted on their tests" lines
(1185, 1191, 1157, 1172, 1173, 1179 and 1212), all Done with `uat-pass`.

---

### 2026-12-23 — configuration only, no deploy (still `v2026.12.19`)

- **Fyers settings for market data:** `FYERS_APP_ID`, `FYERS_SECRET_KEY` and `FYERS_REDIRECT_URI` added to production's env file, checked by name only. The Fyers app is a new one with no order permission. A dated copy of the env file was kept beside it.
- **Droplet resized:** 512 MB / 10 GB → 1 GB / 25 GB, with a kernel update. Production was down about four minutes around 09:40 IST and came back on `v2026.12.19`, schema 0039, with no Traceback. Restore point before the resize: `scope-20261223T040632Z.db`, `integrity_check` ok.
- **Market timer on, then off:** `scope-market.timer` was enabled at 04:20 UTC and disabled about three minutes later. `bar-figures` held the database's write lock for its whole run and `/admin` answered 500 once. The timer stays disabled until TICKET-1408 is live; the price series are not on the server yet (TICKET-1409).
- **Run by:** founder, over SSH. No code or schema change.

### 2026-12-20 — configuration only, no deploy (still `v2026.12.19`)

- **`ADMIN_LOGIN_IDS`:** one id added for a reviewer, after the account had signed up, then `systemctl restart scope`. A dated copy of the env file was kept beside it. On 23 Dec the founder ruled that it stays.
- **Run by:** founder, over SSH. No restore point (no code or schema change).

### 2026-12-19 16:24 IST — `v2026.12.16` → `v2026.12.19`, train 5

- **Deployed:** `v2026.12.19` (`e20155e9`) · **Previous:** `v2026.12.16` (`4aec04d6`)
- **When:** 16:24 IST (10:54 UTC); `Application startup complete` at 10:54:02 UTC · **Run by:** founder, over SSH, with the deployer skill's blocks
- **Restore point:** `scope-20261219T105353Z.db`, `integrity_check` ok · **Schema:** 0031 → **0039**
- **Path B**, approved by the founder by name. `0033` adds a NOT NULL column with a default and `0039` empties `unknown_header`; `0032`, `0035`, `0036`, `0037` and `0038` are additive. The heads block read one chain, `0031 → 0032 → 0033 → 0035 → 0036 → 0037 → 0038 → 0039` (there is no 0034), with no reused revision. The service was stopped before the snapshot.
- **Train:** 56 tickets, shipped under the founder's written exception of 19 Dec: not every ticket carried `uat-pass` at the tag. The pin was `e20155e9` (the merge of #466), rehearsed on staging from that day's production backup, migrations included. Full suite on the pin: 10,416 passed, 12 skipped, 0 failed. Smoke pass on the pin by two testers who did not build it: phone (Nothing Phone 4a, 408 px) Pass, laptop (Brave) Pass.
- **Checked:** no Traceback; `alembic_version = 0039`; `/health` → `v2026.12.19`; `/login`, `/` and `/signup` all 200.
- **Shipped knowingly:** `SCOPE_MARKET_DIR` is not set on production, so the code default applies. Minute bars are still not on production.
- **Open after this deploy:** production UAT of the tickets shipped under the exception (13 still open on 21 Dec). This entry was written on 23 Dec, four days late.

### 2026-12-16 16:47 IST — `v2026.12.10` → `v2026.12.16`, train 4

- **Deployed:** `v2026.12.16` (`4aec04d6`) · **Previous:** `v2026.12.10` (`5c9d4b09`)
- **When:** 16:47 IST (11:17 UTC); `Application startup complete` at 11:17:41 UTC · **Run by:** founder, over SSH, with the deployer skill's blocks
- **Restore point:** `scope-20261216T111733Z.db`, `integrity_check` ok · **Schema:** 0021 → **0031**
- **Path B**, approved by the founder by name. The classifier said READ BY HAND: `0024` adds two NOT NULL columns to `challenge` and backfills every row; `0028` empties `broker_connection` and rebuilds it. Both tables held **0 rows** in production (counted before the stop), and the `broker_connection` export before the migration was empty. The other seven (`0023`, `0025`, `0026`, `0027`, `0029`, `0030`, `0031`) are additive. The heads block read one chain, `0021 → 0023 → … → 0031`, with no reused revision. The service was stopped before the snapshot; downtime was seconds.
- **Train:** 93 tickets, all labelled `train-4` and all `uat-pass` (signed off on TICKET-950, 16 Dec). The pin moved three times during UAT: `97bfbd57` → `1d206238` (#359, January 2025 NIFTY contracts read their own lot; found on staging, a regression against train 3) → `9ff52030` (UAT fixes 1198, 1199, 1203–1205, 1208–1210) → `4aec04d6` (1201, 1202, 1206, 1207, 1211, 1212). Each pin was rehearsed on staging from that day's production backup, migrations included.
- **Packages:** `uv sync` removed `duckdb`, `pandas`, `pyarrow`, `pytz` and added `execnet`, `httpcore2`, `httpx2`, `psutil`, `pytest-xdist`, `truststore`. `deploy/` unchanged since train 3, so no unit or backup-script install and **no sessions were signed out**.
- **Checked:** no Traceback; `alembic_version = 0031`; `/health` → `{"status":"ok","code_version":"v2026.12.16"}`; `/login`, `/` and `/signup` all 200.
- **Shipped knowingly:** 899, 1161 and 1162 need minute bars, which production does not have (`scope-market.timer` is installed but not enabled), so those figures cannot appear yet. 1185 and 1191 accepted on their tests; 1157, 1172, 1173, 1179 and 1212 on their PR tests. The iPhone half of 1210 is owed. TICKET-912 gate 5 (charges reconciled against a real contract note) is still not done. The broker connector stays behind `require_reviewed`: no real account can grant the broker consent (TICKET-896, 1197).
- **Open after this deploy:** the founder's production smoke on a phone; staging moves on to train 5.

### 2026-12-10 11:49 IST — `v2026.11.30` → `v2026.12.10`, train 3

- **Deployed:** `v2026.12.10` (`5c9d4b09`) · **Previous:** `v2026.11.30` (`b4a9889`)
- **When:** 11:49 IST; `Application startup complete` at 06:19:10 UTC · **Run by:** founder, over SSH, with the deployer skill's blocks
- **Restore point:** `scope-20261210T061901Z.db` · **Schema:** 0013 → **0021**
- **Path A**, all eight migrations additive. The chain is `0013 → 0014 → 0015 → 0017 → 0018 → 0019 → 0022 → 0020 → 0021`: the head is 0021, not the highest-numbered file (0022), and there is no 0016. Read from the chain by the heads block.
- **Train:** the pin was `release/train-3-pin` (`470519af` plus #322, cherry-picked), because main had already run 199 commits ahead. It merged into main as #331 so `refresh-staging` would take it. Full suite on the pin: 6850 passed, 0 failed. Ten of the eleven tickets carried `uat-pass`.
- **Packages and units:** `uv sync` installed 23 packages (`fyers-apiv3`, `boto3`, `aiohttp` and their dependencies). `scope-market.service` and `scope-market.timer` installed, new in this tag. `backup.sh` reinstalled. `scope.service` unchanged, so no sessions were signed out.
- **Checked:** no Traceback; `alembic_version = 0021`; `/health` → `v2026.12.10`; `/login`, `/` and `/signup` all 200.
- **Shipped knowingly:** TICKET-1137 with its gate 1 unmet (the held row numbered 19 under "18 trades opened this day"), under a written exception; fixed as 1166 in train 4.
- **Learned:** `refresh-staging` refuses any ref `origin/main` does not hold, so a staging refresh has the same precondition as the tag. Not noticing it cost about four hours of waiting.

### 2026-11-30 08:40 IST — `v2026.11.26` → `v2026.11.30`, train 2

- **Deployed:** `v2026.11.30` (`b4a9889`) · **Previous:** `v2026.11.26` (`09919b5`)
- **When:** 08:40 IST (03:10 UTC) · **Run by:** founder, over SSH
- **Restore point:** `scope-20261130T030958Z.db` · **Schema:** 0013 (0011, 0012, 0013: all additive; Path A; the chain checked by the heads block)
- **Train:** train 2, `09919b5` to `b4a9889` (50 PR merges, ruled 24 Nov on TICKET-1021). UAT on staging: TICKET-1020.
- **Checked:** `Application startup complete` at 03:10:05 UTC with no traceback; `/health` reads `code_version` `v2026.11.30`, the tag; `/login` 200. `scope.service` unchanged, so no session was signed out. The market units are not in this tag and were skipped.
- **Shipped knowingly:** TICKET-912 with its UAT Fail standing (TICKET-1111, ruled on 912). TICKET-1108 not built: admin sessions stay at 30 days.
- **Also installed:** the nightly backup job, from this tag's `deploy/backup.sh`.

### 2026-11-26 13:54 IST — `7a40e2f` → `v2026.11.26`, train 1

- **Deployed:** `v2026.11.26` (`09919b5`) · **Previous:** `7a40e2f0`
- **When:** 13:54 IST (08:24 UTC) · **Run by:** founder, over SSH, with the deployer skill's blocks
- **Restore point:** `scope-20261126T082433Z.db` · **Schema:** 0010 (no migration; Path A)
- **Train:** the first release train. UAT on staging: TICKET-857, 865, 866, 867, 869, 870, 871, 872,
  874, 875, 877 passed; TICKET-864 failed (dev list) and is TICKET-1102, run after the deploy.
- **Found in UAT, shipped anyway:** upload and home return a 500 when a file holds a quantity that is
  not a whole number of lots (TICKET-1103). The same code is on `7a40e2f`, so it is not a train-1
  regression; the founder gave the go knowing it.
- **Pre-flight:** the deployer's where check took the classifier from `origin/main` (the tag predates
  it) and skipped the market units the tag lacks (#260); the heads check read live head 0010.
- **Smoke** (Megha, 26 Nov): 8 ✅ synthetic sample read (19 rows, 17 read, 2 kept with reasons, 8 trades; the first try hung during the 15:06–15:10 outage, the retry worked) · 11b ✅ `/admin` 404 for a non-admin · 861 ✅ back links on `/upload` and `/imports`, fact breadcrumbs · 13 ✅ delete and gone (Megha, 30 Nov 10:32 IST): a team account deleted via /account/delete, the "Deleted" page shown, and signing in afterwards fails with "That login id and password do not match an account." Train-1 production smoke complete.
### 2026-11-06 14:21 IST — configuration only, no code change

- **Deployed:** `7a40e2f` (unchanged) · **Previous:** `7a40e2f`
- **Run by:** founder, over SSH · **Restore point:** none taken (no code or schema change) · **Schema:** 0010
- **What:** a second team admin account. Signed up first, then added to `ADMIN_LOGIN_IDS`, then
  restarted (08:50:05 UTC). `/admin` renders for it.
- **Learned:** an id must be signed up *before* it goes on the admin list. Added first, it silently
  blocks its own sign-up, and the only symptom is "can't sign up or sign in". (Now in `deploy.md` §2.)
- **Open:** there is no password-reset path; one admin account's password is unverified.

### 2026-11-06 14:01 IST — `f496cdd` → `7a40e2f`, admin page enabled

- **Deployed:** `7a40e2f` · **Previous:** `f496cdd`
- **Run by:** founder, over SSH · **Restore point:** not recorded · **Schema:** 0010
- **Train:** #85 (TICKET-852, docs only). No schema or unit change.
- **Found on arrival:** production was already at `f496cdd`, schema 0010, from a deploy between 5 Nov
  20:23 and this one that was never logged. It carried #64 (TICKET-845 layout), #65, #66 (TICKET-848
  admin page), #71–#84, and migration `0010_import_reconstruction_version` (an additive nullable
  column on `import`). Who ran it is not known. This is the deploy the train exists to make
  impossible.
- **What:** `ADMIN_LOGIN_IDS` set in `/etc/scope/scope.env` (the old file kept beside it), after
  checking the account existed. Restarted 08:31:04 UTC, Application startup complete.
- **Smoke:** `/` 200, `/login` 200, `/admin` 404 signed out (correct: the gate answers 404, not 403).
- **Slip:** a placeholder value was written to `ADMIN_LOGIN_IDS` and the service restarted with it
  once (harmless; no such account). Hence "never paste a block with a placeholder in it".

### 2026-11-05 20:23 IST — `ad97504` → `a18d03e`, systemd unit updated

- **Deployed:** `a18d03e` · **Previous:** `ad97504`
- **Run by:** founder, over SSH (Path A plus a unit install) · **Restore point:**
  `/var/backups/scope/scope-20261105T145300Z.db` · **Schema:** 0009 (no migrations)
- **Train:** #55 TICKET-820, #56 TICKET-827, #57 TICKET-823, #59 TICKET-830, #61 TICKET-840,
  #67 TICKET-849, #68 TICKET-842, #69 TICKET-847, #70 TICKET-835. 66 commits, no dependency change.
- **Unit:** `deploy/scope.service` gained `--proxy-headers --forwarded-allow-ips 127.0.0.1` (the
  per-address sign-up cap needs the real address). Copied to `/etc/systemd/system/`, daemon-reload,
  confirmed with `systemctl show -p ExecStart` after the restart.
- **Restart:** Application startup complete 14:53:09 UTC. **Smoke:** `/`, `/login`, `/signup` 200.
- **Side effect, expected:** every session invalidated once (TICKET-849 binds a session to the
  account); every trader signs in again.
- **Rollback:** code only (`git checkout ad97504`, sync, restart); the new unit is harmless under
  old code.

### 2026-11-05 16:41 IST — `ff4e8ce` → `ad97504`, first destructive migration

- **Deployed:** `ad97504` · **Previous:** `ff4e8ce`
- **Run by:** founder, over SSH (stop, then snapshot) · **Restore point:**
  `/var/backups/scope/scope-20261105T111057Z.db` (5.77 MB, integrity_check ok) ·
  **Schema:** 0007 → 0009 (`0008_wtp_asked` new table; `0009_drop_invite_code` drops a table)
- **Train:** #47 TICKET-815, #58 TICKET-826, #60 TICKET-817, #63 TICKET-841 (open sign-up; invite
  gate removed), #53 TICKET-819. 35 commits.
- **What:** service stopped before the backup, so the snapshot is an exact restore point; WAL
  checkpointed; the dropped table's rows exported beside the backup (mode 600). Startup 11:11:05
  UTC, downtime about 15 s. **Smoke:** `/`, `/login`, `/signup` 200.
- **Rollback:** a database restore, not a checkout: `ff4e8ce` expects the dropped table. Sign-ups
  after 11:11 UTC would be lost.
- **Incident:** the block was first pasted on a laptop, not the droplet; `uv sync --no-group
  research` stripped the local research packages (restored with `uv sync --frozen`; the server was
  unaffected). Every deploy block now starts `cd /srv/scope || exit 1`.

### 2026-11-05 14:11 IST — `98687f2` → `ff4e8ce`

- **Deployed:** `ff4e8ce` · **Previous:** `98687f2`
- **Run by:** founder, over SSH · **Restore point:** `/var/backups/scope/scope-20261105T084106Z.db` ·
  **Schema:** 0007 (`0006_report_feedback`, `0007_charges`)
- **Train:** #48 TICKET-816, #49 TICKET-828, #51 TICKET-821, #52 TICKET-832, #62 TICKET-834 (docs),
  and everything merged between #43 and #62. 48 commits; dependencies unchanged.
- **Restart:** Application startup complete 08:41:12 UTC. **Smoke:** `/`, `/login` 200.

### 2026-11-05 00:48 IST — `d4e2014` → `98687f2`

- **Deployed:** `98687f2` · **Previous:** `d4e2014`
- **Run by:** founder, over SSH · **Restore point:** `/var/backups/scope/scope-20261104T191833Z.db`
  (4.6 MB) · **Schema:** 0005 (`trip` gained position, option type, strike, uncapped)
- **Train:** the TICKET-787 epic, the first trader review's fixes, through #43 (TICKET-824). 117
  commits.
- **Restart:** about 3 s, Application startup complete; downtime about 1 s. **Smoke:** `/`, `/login`
  200; the upload page carries "When did you download this file?".
- **Note:** a tester saw "looks the same". That was expected: an existing upload keeps its stored
  reading until it is uploaded again, and the stylesheet may be browser-cached.

---

## Lessons from these runs (folded into `deploy.md`)

- The startup log prints no alembic lines: read the revision with
  `sqlite3 /srv/scope/data/scope.db "select version_num from alembic_version;"`.
  `alembic current` cannot run on its own (its env needs the app's engine).
- An idle SSH session is reset after about 30 minutes: reconnect before pasting, or the block runs
  on your laptop.
- Before any deploy, diff `migrations/versions/` between live and the tag. Any `drop_` or
  `alter_column` means stop before the backup, and rollback is a database restore.
- Diff `deploy/` too: a changed `scope.service` is not applied by checking out code.
- Never paste a block with a placeholder still in it; fill the variable on its first line.
