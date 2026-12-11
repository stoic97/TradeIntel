# Consent for a recurring, read-only broker pull

TICKET-896. Status: **draft wording, unreviewed**. Decisions of 12 Nov 2026 (Pawan) are applied as written. Pawan ruled on the two open points on 16 Nov 2026. On 25 Nov 2026 TICKET-1062's ruling B replaced "kept only while a fetch runs" with "kept between visits"; TICKET-1186 built it as consent version 2. Both are in the last sections.

## The decision

Uploading a file is agreeing to one diagnosis of that file. A broker connection is a standing permission to fetch his trades again and again, including months he would not have chosen to send. It is its own consent, never an amendment to the diagnosis consent.

Settled: connections are for subscribers only (free visitors upload by hand); disconnect is one action that deletes the key at once and keeps his reports; retention is the existing wording, no new period; the promise is the sentence in `READ_ONLY_PROMISE`; `/delete` removes the stored key.

## The wording

The words live in `services/production/accounts/consent.py` (`BROKER_PULL`, `broker_pull_wording()`). It covers what we fetch (and that Dhan is named), how often, the read-only promise, how long, how to stop, and what stopping keeps. Version `broker-2-draft` (TICKET-1186; version 1 was `broker-1-draft`), `reviewed=False`: `require_reviewed` refuses it for a real account, so nobody can grant it until it is reviewed and the version is bumped.

## What changes in the consent ledger

- A new kind, `broker_pull` (`ConsentPurpose.BROKER_PULL`). No table change: `consent_event.purpose` is plain text.
- Grant and withdrawal are new rows, as for every consent. Each row stores the exact words shown and its own `terms_version`.
- A grant counts only against its own text's version (`consent.version_in_force`). Before this change every purpose was compared with the diagnosis text's version, which would have shown a broker grant as "on an older text" and sent the trader back to the consent screen.
- The diagnosis text stays at version `1`; nobody is asked to agree to it again.
- New table `broker_connection` (migration `0017`): trader, broker, encrypted key, time. Under version 1 it existed only for the length of a fetch (Pawan, 16 Nov). Since version 2 (TICKET-1186, migration `0028`) it also holds the broker's expiry and when the last fetch began, and the key is kept between visits until he disconnects, `/delete` runs, or the broker's key expires; `deletion.py` names it, `nothing_remains` checks it.
- Not built here: the connect and disconnect pages, the subscriber check (no subscriber flag exists in the code yet), and the fetching itself.

## What today's consent says that a scheduled pull would contradict

1. `what_we_store`: "The file you upload, exactly as your broker produced it." A pull has no file; the trades arrive through the broker's service.
2. `who_can_access`: "No external service touches anything derived from it ... this page names the service before it does." A pull calls Dhan. The broker text names Dhan; the diagnosis text does not need to change while the connection is off.
3. The sign-up door (`api/door.py`): "You give us: The trade file your broker lets you download. Never your broker login." A connection holds a key made from the trader's broker login. Also "Cost: Free today" against subscribers-only.
4. `what_deletion_covers` does not mention a stored key. The broker text adds it.
5. The delete pages say two rows survive (the consent record and the deletion record). `delete_trader` deletes the consent rows, and `admin.html` says so; only the deletion record survives. This predates 896 and is not fixed here.
6. `docs/runbooks/data-flow-map.md` had no row for the key or for Dhan, says the consent text may name no system that is not on its list, and says there is "no outbound HTTP client" (release-gate item 2). Two rows are added here, marked not in use yet. Item 2 must be rewritten when the connector is switched on (the connector ticket).

## Rulings (Pawan, 16 Nov 2026)

- **The narrower sentence.** Decision 4's "we can never" is a claim about what the key can do, and the 901 note shows Dhan has no read-only key. `READ_ONLY_PROMISE` now says what Scope does plus the plain fact about the key. The text stays unreviewed until the order/modify/cancel rejection test (901 note, step 3) passes on a consenting account.
- **Fetch on open, no schedule.** "When you open Scope, we fetch the trades you've made since the last time." The key is kept only while a fetch runs, then deleted (superseded on 25 Nov by ruling B, below); the table and the disconnect and delete paths stay for a fetch in progress. A schedule would be a new consent version and he is asked again. The delete-page point (contradiction 5) is left out of this PR and raised as its own ticket.

## Ruling B: the key kept between visits (TICKET-1062, built in TICKET-1186)

Pawan, 25 Nov 2026 (TICKET-1062, comment 17392): "maximum ease is preferred". The trader connects once. Scope keeps his key, encrypted, between visits, and each time he opens Scope it fetches the trades since the last fetch. The key is deleted at whichever comes first: he disconnects, he deletes his account, or the broker's own key expires. On expiry Scope deletes its copy and asks him to connect again. Using a broker's longer-lived refresh credential is not part of this ruling.

What was built (TICKET-1186):

- `store_key` keeps the key with the broker's expiry (`key_expires_at`, NOT NULL) and refuses it unless his latest broker decision is a grant on the version in force. A grant on version 1 is "on an older text", so the consent screen asks him again before anything is kept.
- `fetch_on_open` is what opening Scope calls. On an expired key it deletes Scope's copy and answers that he must connect again. Otherwise it hands the key and the time the last fetch began to the fetch it is given, and moves that time on only once the fetch returns.
- The fetch itself, and the connect and reconnect pages, are the connector's ticket (TICKET-1190). Gate 1 of TICKET-1186 was amended to this on the ticket (comment 18014).

Consent version 2 replaces the version 1 sentence "To fetch, we hold a connection key for your account only while a fetch is running, then it is deleted. It is stored encrypted and never shown." with the words D9-signed by rikk on 11 Dec 2026 (TICKET-1186, comment 18014):

> To fetch, we keep a connection key for your account between your visits, stored encrypted and never shown, until you disconnect or Dhan's key expires, whichever comes first. When Dhan's key expires, we delete our copy and ask you to connect again.

Version 2 stays unreviewed until the order/modify/cancel rejection test (16 Nov ruling) has passed. Signing the words does not make it grantable by a real account.

### How long each supported broker's key lasts

Dhan is the only supported broker. Source: DhanHQ API v2 documentation, Authentication, in the site's full-text export (https://docs.dhanhq.co/docs-export.md, generated 25 Nov 2026, read 11 Dec 2026). The page moved from the address cited in `broker_connector_note_v1.md` (https://dhanhq.co/docs/v2/authentication/ now redirects to https://docs.dhanhq.co/api/v2/authentication/).

| How the key is made | How long it lasts, in Dhan's words | Renewal |
|---|---|---|
| Access token from Dhan Web | "an Access Token valid for 24 hours" | `RenewToken` gives "another 24 hours" to an active token only: "Renewing an expired token returns an error." |
| API key and secret (individual), then Consume Consent | The key and secret: "valid for 12 months from the date of generation". The access token: not stated as a figure; the response carries `expiryTime`, "ISO timestamp when the access token expires". | As above |
| Partner flow, then Consume Consent | Not stated as a figure; the response carries `expiryTime`, with the same description | As above |

What Scope stores as `key_expires_at` is the broker's own `expiryTime` for that key, not a figure from this table. The examples in Dhan's documentation write `expiryTime` with no time zone (for example `2025-01-01T09:00:00.000`), so the connector has to establish its zone on a live account before trusting it. Until a live account is measured, treat a key as lasting about a day, the figure `broker_connector_note_v1.md` gives.
