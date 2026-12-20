# Consent for a recurring, read-only broker pull

TICKET-896. Status: **draft wording, unreviewed**. Decisions of 12 Nov 2026 (Pawan) are applied as written. Pawan ruled on the two open points on 16 Nov 2026. On 25 Nov 2026 TICKET-1062's ruling B replaced "kept only while a fetch runs" with "kept between visits"; TICKET-1186 built it as consent version 2. On 18 Dec 2026 TICKET-1275 made version 3, which names Dhan, Zerodha, Upstox and Groww and says how each connects (rikk's founder ruling, TICKET-1269 comment 18500); its new sentences were D9-signed by rikk that day (TICKET-1275, comments 18486 and 18501, signed in 18492 and 18502). All three are in the last sections.

## The decision

Uploading a file is agreeing to one diagnosis of that file. A broker connection is a standing permission to fetch his trades again and again, including months he would not have chosen to send. It is its own consent, never an amendment to the diagnosis consent.

Settled: connections are for subscribers only (free visitors upload by hand); disconnect is one action that deletes the key at once and keeps his reports; retention is the existing wording, no new period; the promise is the sentence in `READ_ONLY_PROMISE`; `/delete` removes the stored key.

## The wording

The words live in `services/production/accounts/consent.py` (`BROKER_PULL`, `broker_pull_wording()`). It covers what we fetch (and which brokers are named), how long each broker's key lasts, how often, the read-only promise, how long, how to stop, and what stopping keeps. Version `broker-3-draft` (TICKET-1275; version 2 was `broker-2-draft`, kept in the code as `BROKER_PULL_V2` because a grant on it is answered from its own words; version 1 was `broker-1-draft`), `reviewed=False`: `require_reviewed` refuses it for a real account, so nobody can grant it until it is reviewed and the version is bumped.

**Version `broker-3.1` (TICKET-1342), in force.** Version 3 with Fyers named in it, the way version 3 names its brokers, and nothing else changed: Fyers in the list of brokers he can connect ("Dhan, Zerodha, Upstox, Groww or Fyers"), Fyers beside Zerodha and Upstox where Scope keeps the app's key and secret, and Fyers' own key-life and order lines in version 3's form. Every other sentence is version 3's, word for word; version 3 is kept in the code as `BROKER_PULL_V3`, because a grant on it is answered from its own words. A new version rather than an amendment, because version 3 is reviewed for real accounts and grants on it are stored against its words; a grant on version 3 is asked again on his next visit, as for every new version. `reviewed=True` under the founders' switch-on ruling of 20 Dec 2026 (TICKET-1269 comment 18773). The new sentences are on TICKET-1342's D9 request.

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

Version 3 names Dhan, Zerodha, Upstox and Groww. Each row quotes the broker's own documentation, with its address and the date it was read.

| Broker | The key Scope keeps | How long it lasts, in the broker's words | Source, and when it was read | Could the key place an order? |
|---|---|---|---|---|
| Zerodha | Kite Connect access token, made when he signs in on Kite | "it'll expire at `6 AM` on the next day (regulatory requirement)"; also earlier, if he logs out of every Kite session | https://kite.trade/docs/connect/v3/user/, read 18 Dec 2026 | Yes. Kite Connect has no read-only key for an ordinary app; the docs offer a long-lived read token only "to certain approved platforms" |
| Upstox | API v2 access token, made when he signs in on Upstox | "has a specific validity period that lasts until `3:30 AM` the following day, regardless of the time it was generated" | https://upstox.com/developer/api-documentation/get-token/, read 18 Dec 2026 | Yes |
| Groww | Access token he makes on Groww's API keys page and pastes here | "(Expires daily at 6:00 AM)" | https://groww.in/trade-api/docs/curl, read 18 Dec 2026 | Yes |
| Fyers | API v3 access token, made when he signs in on Fyers with his own non-trading app (version 3.1) | "Access tokens expire daily at 6:30 AM. Generate a new token after 6:30 AM for it to remain valid throughout the day." The sign-in also answers a refresh token; the docs give it no lifetime and no refresh call, so Scope never keeps it | https://fyers.in/api-docs/v3/api/authentication/individual-app/, read 20 Dec 2026 | Only if his app has Fyers' Order Placement permission: "a Basic app cannot place orders even with a valid access token", and "you cannot call an API outside your app's granted permissions" (https://fyers.in/api-docs/v3/getting-started/create-an-app/permission-templates/). The steps ask for Transactions Info; Scope cannot check which he chose, so the consent says the key could place an order |
| Dhan | See the Dhan table below | "valid for 24 hours" (access token); the consent flow returns its own `expiryTime` | https://docs.dhanhq.co/docs-export.md, read 11 Dec 2026 | Only from an address he registers with Dhan himself |

**How each broker connects (rikk's founder ruling, 18 Dec 2026, TICKET-1269 comment 18500).** Dhan and Groww connect by a pasted access token, which he replaces when it expires. Zerodha and Upstox connect through a free app he makes on the broker's developer site: he gives Scope the app's key and secret once, and signs in at the broker each morning. Their daily sign-in can only be turned into a key with that secret (Kite's checksum is made from the API key, the request token and the API secret; Upstox's token call takes the client secret), so Scope keeps the app's key and secret, encrypted under the same file key and never shown, until he disconnects or deletes his account. This overrides ruling B's exclusion of a longer-lived credential (below). On its own the secret can neither read his trades nor place an order: each day's key still needs his own sign-in, with his password and 2FA, on the broker's page. Groww's API may need a paid plan and its order list covers the day only; TICKET-1278 records that.

**Fyers, as built (TICKET-1342).** Fyers connects as Zerodha does: a free non-trading app he makes on Fyers' API dashboard, its App ID and Secret ID kept in `broker_app` through `store_app`, his Fyers client ID checked against the account he signs in with (`GET /profile`, `fy_id`), and the day's key kept through `store_key`, ending at the next 06:30 IST or at the token's own `exp` where that is earlier. The client (`accounts/fyers_client.py`) sends `GET /profile`, `GET /tradebook` and the one `POST /validate-authcode` (whose `appIdHash` is SHA-256 of `app_id:app_secret`, so the secret itself is never sent), and refuses anything else, an order above all, before it is sent; a test pins it. It shares nothing with the server's market-data login to Fyers (`services/production/market`): its own app, token, table rows and client, and not Fyers' own library, which can place orders. Fyers' trade book is the day's trades only, so each visit reads today's trades and the connect tab says, before he connects, that his Trade Book file fills the days before. Fyers' Trade History report reads past days, but its documentation gives no earliest date; it stays out of the client until it is measured on a consenting live account. Round 1 on TICKET-1342 has each source.

**Zerodha, as built (TICKET-1276).** The app's key and secret, and his Zerodha client id, are kept in their own table, `broker_app` (migration `0034`), written by `store_app` under the same grant check as `store_key`; the row outlives the day's key and goes with Disconnect and with `/delete`. The day's key is kept through `store_key` and ends at the next 06:00 IST, Kite's "6 AM on the next day". The client (`accounts/kite_client.py`) sends `GET /user/profile`, `GET /trades` and the one `POST /session/token`, and refuses anything else before it is sent; a test pins it. Kite gives an app the day's trades only, so each visit reads today's trades and the connect tab says, before he connects, that his Console tradebook fills the days before. Still to measure on a consenting live account: how far back `/trades` reaches, the zone of its timestamps, and the order-rejection test with the held key.

Upstox also issues an Analytics Token. The docs describe it as "a long-lived access token (1-year validity) that provides read-only access", and say "The Analytics Token does not support trading operations" (https://upstox.com/developer/api-documentation/analytics-token/, read 18 Dec 2026). Upstox's trade history over a date range is `GET /v2/charges/historical-trades`, which covers "data only for last 3 financial years" (https://upstox.com/developer/api-documentation/get-historical-trades/, read 18 Dec 2026). Version 3 describes the daily token, the one the Upstox connector ticket (TICKET-1277) starts from. If that ticket measures on a live account that the Analytics Token reads the trade history, switching to it removes both the daily sign-in and the order risk for Upstox; the switch is a new version.

**Which keys could place an order, and what stops Scope (gate 5).** Zerodha's, Upstox's and Groww's daily keys can place orders, and Dhan's can from an address he registers with Dhan. Version 3 therefore keeps the 16 Nov wording: it says what Scope does ("Scope never places, changes or cancels an order") and, for each broker, the plain fact about the key. Two things stop Scope using a key to place an order. First, each connector asks its broker only for his trades. TICKET-1276 (Zerodha), TICKET-1277 (Upstox) and TICKET-1278 (Groww) each carry a test that their client sends only read requests, to the trade paths and nothing else; Dhan keeps the order-rejection test (TICKET-1197). Second, `reviewed` stays False, so no real account can grant version 3, until those checks have passed for every broker the text names.

#### Dhan

Source: DhanHQ API v2 documentation, Authentication, in the site's full-text export (https://docs.dhanhq.co/docs-export.md, generated 25 Nov 2026, read 11 Dec 2026). The page moved from the address cited in `broker_connector_note_v1.md` (https://dhanhq.co/docs/v2/authentication/ now redirects to https://docs.dhanhq.co/api/v2/authentication/).

| How the key is made | How long it lasts, in Dhan's words | Renewal |
|---|---|---|
| Access token from Dhan Web | "an Access Token valid for 24 hours" | `RenewToken` gives "another 24 hours" to an active token only: "Renewing an expired token returns an error." |
| API key and secret (individual), then Consume Consent | The key and secret: "valid for 12 months from the date of generation". The access token: not stated as a figure; the response carries `expiryTime`, "ISO timestamp when the access token expires". | As above |
| Partner flow, then Consume Consent | Not stated as a figure; the response carries `expiryTime`, with the same description | As above |

What Scope stores as `key_expires_at` is the broker's own `expiryTime` for that key, not a figure from this table. The examples in Dhan's documentation write `expiryTime` with no time zone (for example `2025-01-01T09:00:00.000`), so the connector has to establish its zone on a live account before trusting it. Until a live account is measured, treat a key as lasting about a day, the figure `broker_connector_note_v1.md` gives.
