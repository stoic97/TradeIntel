# Data-flow map — every system that touches a tradebook

PRD v1.2 §10, release-gate item 1. **The consent text may name no system that is
not on this list, and this list may contain no system nobody has checked.** If
data is ever stored somewhere not here, add it here before doing anything else.

Status: written 21 Oct 2026, against the code as it stands. Not yet verified on a
running server — that happens with the deployment, and this line changes then.

## What counts as a trader's data

The uploaded file; anything reconstructed from it (fills, trips, open positions,
skipped rows); anything written from those (Journals, their field entries, risk
declarations, dwell events); what he answers about his record (his guess before
the reveal, whether a chapter matches his trading, and why not, what he writes on
the leaving card, and the taps he gives to a Journal day's questions); and the account that ties them together. A
count taken from his history is his data too.

## The systems

| System | What it holds | Encrypted | Retention | Deletion reaches it |
|---|---|---|---|---|
| The droplet's disk — SQLite database | Every table: account, consent, imports, rows, trips, Journals, fields, dwell, the guess, chapter feedback, the leaving card (shown once; his answer in his own words), whether he remembered a Journal's day (yes or no, with the day's age; TICKET-906), his answers to a Journal day's questions (`journal_day_answer`: yes, no or this looks wrong, with the question as he saw it, the day and when; a changed answer is a new row; never a typed word; TICKET-915), which report pages and hero screens he opened in each upload (`fact_read`: the page's key, the period and book he read it through, and when; nothing else of the visit; TICKET-1367) | No, file permissions only | Until deleted | Yes, `accounts/deletion.py` |
| The droplet's disk — file store | The uploaded file, byte for byte | Yes, Fernet, key in `/etc/scope/`, never in the repo or in Scope's own backups (DigitalOcean's weekly images are of the whole disk, so they hold it too) | Until deleted | Yes, same module |
| The droplet's disk — SQLite database, `broker_connection` table (TICKET-896; not in use yet: no connector calls it, TICKET-1190) | One trader's connection key for his broker, with the broker's name, the time it was made, the broker's own expiry for it, when the last fetch began, and when and by which kind (one word, never an error's text) the last fetch failed. Once a pasted-token broker's key ends or is refused, the key is deleted and the row stays with no key and the account it was for, until he reconnects or disconnects (TICKET-1337). The key and secret of the app he made on his broker's developer site are in `broker_app`, next row | Yes, Fernet, the same key as the file store: `SCOPE_FILE_KEY`, in `/etc/scope/scope.env` on the droplet (mode 0600) and in the password manager, never in the repo. Written only by `accounts/broker_connection.py` `store_key`, opened only through its one decrypt (`_decrypt`, through `_open`), for a fetch (TICKET-1061; `key_for_visit` since TICKET-1186) | Between visits, until whichever comes first: he disconnects, he deletes his account, or the broker's own key expires (TICKET-1062 ruling B, built in TICKET-1186) | Yes, `accounts/deletion.py`, and the Disconnect action |
| The droplet's disk — SQLite database, `broker_app` table (TICKET-1276; Zerodha's connect) | The key and secret of the app he made on his broker's developer site (Zerodha's Kite Connect), and his broker account's id, which each sign-in must match. Pages show the id's last four characters only. Also the days a fetch with the app read (`fetched_days`, dates only), so the connect page can name a trading day between two fetches that no fetch read, and the trading days the after-close sync found his day's key ended (`missed_days`, dates only; TICKET-1338, migration 0046) | Key and secret: yes, Fernet under `SCOPE_FILE_KEY`, written only by `accounts/broker_connection.py` `store_app` and opened only through the same one decrypt. The account id: no, file permissions only; it names his account and is not a credential | Until he disconnects or deletes his account (rikk's founder ruling, 18 Dec 2026, TICKET-1269): unlike the day's key, it outlives each morning's expiry so he only signs in again | Yes, `accounts/deletion.py`, and the Disconnect action |
| The droplet's disk — SQLite database, `api_key` table (the API) | One row per API key an account made on its account page: the SHA-256 of the key (the key itself is shown once and never kept), its first ten characters, when it was made, last used and revoked | The key is not kept, only its hash, which can't be turned back into the key | Until he revokes it, which keeps the row as revoked, or deletes his account | Yes, `accounts/deletion.py` with the account. The API's own delete (`?delete=after`, `DELETE /api/v1/tradebooks`) removes every file of the account and everything built from them, the same tables the demo's removal takes, and keeps the account, its consent and its keys (`remove_records`) |
| The droplet's disk — SQLite database, `google_sign_in` table (TICKET-1383; off until consent version 2 is signed) | One row per account that chose Continue with Google: Google's own id for the Google account (`google_sub`, how the account is found, never by email), the Google account's email (shown to him on /account, never used to find the account), and when it was connected. Nothing else of Google's: no token, no name, no picture | No, file permissions only. The client secret that signs Scope's requests to Google is not here: it is `SCOPE_GOOGLE_CLIENT_SECRET` in `/etc/scope/scope.env` on the droplet (mode 0600) and in the password manager, never in the repo | Until he disconnects it on /account (an account with a password only) or deletes his account | Yes, `accounts/deletion.py`, and the Disconnect action |
| The droplet's disk — SQLite database, `unknown_header` table (TICKET-1287) | The column names of an uploaded file no broker's map reads, normalised (lower case, punctuation as spaces), with how many times that header was seen and the first and last time. No row, no file name (a file name can carry an account id), no account id, no trader id: a line that holds a digit or an `@` is never taken as a header. The admin page lists them, and the next broker's map is drafted from them | No, file permissions only | Kept, as a list of file formats | n/a: nothing of a trader's |
| Google's sign-in (accounts.google.com and its token endpoint; TICKET-1383, off until consent version 2 is signed) | His browser goes to Google's sign-in page and back; then Scope sends Google the one-time code with Scope's client id and secret, and Google answers with who signed in: its id for the account and the account's email. Scope asks for `openid email` only. Nothing of his record is sent to Google | In transit, HTTPS | Theirs: Google keeps its own record of his sign-ins | No: we delete our row; what Google holds is Google's |
| Dhan's trading API (TICKET-896; not in use yet) | Receives our request for his trades, carrying his connection key, and sends his trades back. Nothing else of his is sent | In transit, HTTPS | Theirs | No: we delete our key and our copy; what Dhan holds is Dhan's |
| Zerodha's Kite Connect API (named in broker consent version 3, TICKET-1275; built in TICKET-1276, open to development accounts only while that consent is unreviewed) | Receives our request for the day's trades, carrying his app's key and the day's key, and sends his trades back; and, once a morning, his sign-in's request token with a checksum made from his app's secret (never the secret itself), answered with the day's key. Nothing else of his is sent | In transit, HTTPS | Theirs | No: we delete our key and our copy; what Zerodha holds is Zerodha's |
| Upstox's API (named in broker consent version 3, TICKET-1275; not in use yet, TICKET-1277) | Receives our request for his trades, carrying his connection key, and sends his trades back. Nothing else of his is sent | In transit, HTTPS | Theirs | No: we delete our key and our copy; what Upstox holds is Upstox's |
| Groww's Trade API (named in broker consent version 3, TICKET-1275; not in use yet, TICKET-1278) | Receives our request for his trades, carrying his connection key, and sends his trades back. Nothing else of his is sent | In transit, HTTPS | Theirs | No: we delete our key and our copy; what Groww holds is Groww's |
| Fyers' API v3, the trader's own connection (named in broker consent version 3.1, TICKET-1342) | Receives our request for the day's trades and his profile's client ID, carrying his app's ID and the day's key; and, once a morning, his sign-in's auth code with `appIdHash`, a SHA-256 made from his app's secret (never the secret itself), answered with the day's key. Nothing else of his is sent. Separate from the server's own market-data login to Fyers (ADR 008), which carries no trader's data | In transit, HTTPS | Theirs | No: we delete our key and our copy; what Fyers holds is Fyers' |
| Weekly droplet backups (DigitalOcean) | An image of the whole disk: last week's copy of both of the above, and `/etc/scope/` with the keys | As on disk | DigitalOcean droplet backups: weekly, the four most recent kept. Each is gone within 30 days | No — by retention, not by code. Checked by the runbook |
| Scope's nightly copies on the droplet (`/var/backups/scope`, `deploy/backup.sh`) | Each night's copy of both of the above, the restore points a deploy takes, and anything else left in the directory; all go by age | Database: no, file permissions only. Files: yes, as on disk | Scope's own nightly copies: 29 days on the droplet and in Spaces (BLR1); the Spaces lifecycle rule deletes at 30 | No — by retention, not by code. Checked by the runbook |
| DigitalOcean Spaces, BLR1, the product account (TICKET-941) | The same nightly copy, off the droplet | Yes: the database copy is encrypted with the file key before it leaves; the files are encrypted already; the key is never uploaded | Scope's own nightly copies: 29 days on the droplet and in Spaces (BLR1); the Spaces lifecycle rule deletes at 30 | No — by retention, not by code. Checked by the runbook |
| DigitalOcean Spaces, BLR1, the same bucket under `market/` (train 3) | The exchange's 1-minute bars, one file per trading day, copied each night from `/srv/scope/data/market`. No trader data of any kind | No: public exchange data | Kept: the bucket's 30-day lifecycle rule is scoped to `scope/`, because an expired contract's bars cannot be fetched again | n/a: nothing of a trader's |
| Let's Encrypt | The hostname `scope.plusev.in`. No trader data of any kind | n/a | Theirs | n/a |
| The trader's own browser | A signed session cookie. No trade data | Signed, not encrypted | 30 days, or sign-out | n/a |
| The app's memory | The network address a new account came from, only in memory, so the sign-up cap can count it. Never written to the database or a file | No | An hour, or until a restart | Nothing of his to delete |
| The droplet's journal, the broker sync (`journalctl -u scope-broker-sync`; TICKET-1338) | One line per connection each run: the trader's id, the broker's name, the outcome word and a reason word; then a count. **Never** a key, a token, a secret, an account number, a trade or a figure (`tests/unit/api/test_broker_sync.py` plants each made-up one and searches the log) | No; as the app's journal | As the app's journal | Nothing of his to delete: it holds his number, never his words or figures |
| The droplet's journal (journald; `journalctl -u scope`; TICKET-938) | The app's own log, written to stderr and taken by systemd: one line per request (method, path without its query string, status, milliseconds, the trader's id, the code version); a stack trace for an unhandled error; one line each for an admin page view, a classify, a deletion (trader id and outcome) and an upload (import id, outcome, row counts). **Never** a request body, a query string, a login id, a password, a file name, a file's contents or a rupee figure (`tests/unit/api/test_request_logging.py` plants each and searches the log) | No. Who can read it: root and the `adm` and `systemd-journal` groups, systemd's default; the `scope` user does not. Confirm on the droplet | journald's default, because nothing in `deploy/` sets `SystemMaxUse` or a retention: the journal is capped at a share of the disk (10%, at most 4 GiB) and drops its oldest entries first. **Not yet read on the droplet**: confirm with `journalctl --disk-usage` and `/etc/systemd/journald.conf` at the TICKET-938 deploy, and write what it says here | Nothing of his to delete: it holds his number, never his words or figures |
| Caddy's access log (the server's logs before TICKET-938) | Request paths and status codes. **No request bodies, no uploaded content, no figures**. The address logged includes its query, so the Zerodha callback's line holds Kite's request token, and the Fyers callback's line holds Fyers' auth code: each single-use, spent within seconds by the exchange, and useless without his app's secret, which never appears in any address | No | Rotated at 14 days | Nothing of his to delete |

**That is the entire list today.** The broker rows above (the stored key, and Dhan's, Zerodha's, Upstox's and Groww's services) are listed ahead of their connectors and are not in use until each is built and the consent text naming it is reviewed. When that happens the "no outbound HTTP client" statement under release-gate item 2 stops being true and is rewritten in the connector ticket. No analytics. No error reporting. No email service.
No CDN: every asset, including HTMX, is served from `static/`. No third-party
font. A test asserts that no rendered page contains an absolute URL, so adding one
breaks the build rather than quietly adding a row to this table.

## Release-gate item 2 — analytics and error reporting receive no trade data

Verified by there being none, which is a stronger statement than a configuration:
there is no analytics client and no error reporter in the runtime dependencies. The
check is `pyproject.toml` plus the no-absolute-URL test, not a vendor's documentation.

Outbound calls: once the broker connectors are switched on, the only services Scope
calls are the brokers a trader connects, each listed above: Dhan's trading API,
Zerodha's Kite Connect API, Upstox's API, Groww's Trade API and Fyers' API. Each call carries his connection key and
asks for his trades; none sends a trade, a figure or anything derived from his data,
and none is analytics or error reporting. Until a connector is built none of them is
called (TICKET-1275; the connectors are TICKET-1190, TICKET-1276, TICKET-1277 and TICKET-1278).

## Release-gate item 3 — the deletion runbook, executed

`tests/unit/accounts/test_deletion.py::test_the_deletion_drill_the_release_gate_asks_for`
builds a fixture account with data in every location this code can reach, deletes
it, and checks every one afterwards, including the encrypted file on disk. It runs
on every commit.

What that drill does **not** cover, and what a person therefore has to do once on
the real server before the first partner uploads:

1. Delete a fixture account on the server itself, through the page.
2. Confirm the file is gone from the file-store directory on the droplet.
3. Confirm it is gone from the database.
4. Confirm the backup containing it ages out, and record the date it does.
5. Write the row in the deletion log on the server, `/srv/scope/data/deletion-log.md` (never in git; see data-deletion.md).

Until step 4 has been seen to happen once, the 30-day sentence in the consent text
is a setting we believe rather than one we have watched work.
