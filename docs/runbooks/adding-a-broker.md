# Adding a broker

A broker's file is read from a declared map, not from hand-written code (TICKET-1287). Its
`services/production/ctr/adapters/<broker>_filemap.yaml` names the exports the broker offers
and carries a `read:` section: the columns, their words, the formats, and the one named symbol
decoder. One generic reader (`ctr/adapters/columns.py`) turns any map plus a file into the same
fills. The map is checked against the schema (`ctr/adapters/read_map.py`) when the app starts,
so a bad map stops the start-up with the field named and never fails on a trader's upload.

No model is called anywhere in this, and no trader's rows are read by anything but the reader.

Dhan and Groww are still read by their hand-written readers; Zerodha, Upstox, Angel One and
Fyers are read from their maps.

## 1. Store the header

When an upload matches no map, Scope keeps the file's column names, normalised (lower case,
punctuation as spaces), and nothing else: no row, no file name (a file name can carry an
account id), no account id, no trader id. It counts each header and keeps the first and last
time it was seen (`ctr/intake/unknown_headers.py`, table `unknown_header`).

The admin page lists them under **Files no map reads**, the most seen first, each with its id.
Start from the top.

## 2. Draft the map

```
uv run python -m services.production.api.cli draft-map <id> --out <broker>_filemap.yaml
```

This writes a draft from the stored names alone, by the synonym table in
`ctr/adapters/draft_map.py` (trade date, order execution time, buy/sell, transaction type, qty,
trade price, avg price, and so on). Each field gets one column, with a score: 1 for a name that
is a synonym, 0.6 for a name that holds one as whole words, 0.4 for a name a synonym holds.
`picks` lists each pick with the other columns it considered; `missing` lists the fields every
map needs that the names did not give. The same names always give the same draft.

The draft is `verified: false` and incomplete on purpose.

## 3. Complete it

From the broker's own help pages, checked against public readers of the same file where there
are any (read, never run), and never from a trader's file:

- `broker`, `adapter_id` (`<broker>_<export>_v1`), `version`, `quantity_unit`, and `exports`:
  every export the broker offers, by its own name and where it lives, exactly one of them the
  one we need.
- `read.broker_id`, `read.file` (csv, xlsx).
- `read.header`: the columns in the order the record's text is written in; `optional` for a
  column some downloads leave out; `aliases` for another name the broker's own files use.
- `read.rows` (rows refused or kept by a column's value) and `read.not_a_trade` (the broker's
  own lines: a note under the table, an offsetting entry). Those are counted and set aside with
  their reason, never read as fills.
- `read.timestamp`: one column with its formats, or a `date` and a `time` column; the zone
  (IST unless stated); whether a workbook may store it as Excel's day number.
- `read.side` (the words that mean buy and sell), `read.quantity` (units or lots),
  `read.price` (one column or one per side; the trade's total, and how the two must agree),
  `read.exchange` (the column and its aliases, NFO to NSE and so on), `read.product`.
- `read.instrument`: one decoder from `ctr/adapters/symbols.py` and the columns it reads, by
  role. A new symbol grammar is the only code a broker may need: add it to `DECODERS`, with a
  unit test on made-up symbols.
- `read.trade_id` (a broker whose rows carry a trade id) or `read.overlap` (one file per
  period): how files of one record are read together.
- Each refusal reason is the broker's own sentence, a template filled from the row. A reason
  that says a contract could not be told apart uses the words the row page reads as line A
  ("contract", "expiry", "instrument cannot be identified", "unknown month").

## 4. Make a fixture

Write `scripts/make_<broker>_fixture.py`: a made-up file in the broker's shape, with every case
the map claims (a share, a weekly and a monthly option, a future, each refusal, each line that
is not a trade). Every name, code, id and figure is made up. Work each trip's figure by hand
before running anything, then write the golden:

```
uv run python scripts/regenerate_golden.py --<broker>
```

Add the flag to `scripts/regenerate_golden.py`, name both files in `read.fixture` and
`read.golden`, and add `tests/reproducibility/test_golden_<broker>.py` with the hand-worked
figures. A map without a fixture and a golden does not load, and
`tests/unit/intake/test_column_maps.py` fails for it.

## 5. Verify

Add the map's name to `MAPPED` in `ctr/intake/outcomes.py`. Then:

- `tests/unit/intake/test_column_maps.py` checks the map's required columns match no other
  broker's file, and no other map's match this one's. Two maps that both fit one file would be
  refused at upload, naming both; the test keeps that from ever happening.
- The map stays `verified: false` until a real export has been read against it by its owner
  and the comparison is on the ticket. Production refuses an unverified map, and the admin
  page's health panel says which.

## Before a checked reader: the columns the trader confirms

Until a broker's map is verified, its file is read from the columns the trader confirms
(`ctr/intake/confirmed.py`, the page at `/upload/columns/{id}`). He taps a header for the
symbol, buy or sell, quantity, price, date, time and exchange (or says the file has none), and
says whether the quantity is in lots or in units; nothing is read until every answer is in. What
this reading takes, and what it refuses:

- **Dates are read day-first only** (`17-11-2026`, `17/11/2026`, `17-Nov-2026`, or ISO
  `2026-11-17`). A file written month-first is misread for days up to the 12th (`03/04` is read
  as 3 April) and refused after (`04/13` has no 13th month). No broker we know writes
  month-first; if one does, it needs a checked reader, not the confirm page.
- **Times are India time (IST)**, as the page says beside the time.
- **Lots or units.** With lots, each quantity is multiplied by its contract's lot size from the
  instrument profiles (`ctr/profiles/`); a contract with no known lot size is refused with its
  reason. Scope picks units only where every quantity is a whole number of its contract's known
  lot size and some lot is more than one; otherwise it shows no pick.
- **The symbol** is a future's or an option's exchange trading symbol, or a share's: letters,
  digits, `&` and `-` only, no spaces, and not a summary word (`TOTAL`, `NET`, `GRAND TOTAL`,
  `SUBTOTAL`, ...). Anything else is refused with its reason. A share is read on NSE, or on BSE
  where the exchange column he confirmed says BSE.
- **Charges are never worked out**, and every page says the record was read from his confirmed
  columns, not a checked reader.
- **Production.** A confirmed reading is not refused for an unverified map: an Upstox or Angel
  One file may be read this way in production while their maps are unverified, because the page
  says how it was read. Their unverified maps themselves are still refused.

When the broker's map is verified, the reading is out of date and the trader is offered a read
again by the checked reader; the line goes.
