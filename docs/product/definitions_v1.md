# Scope v1 — definitions reconciled

*PRD v1.2 §12 step 0 · 16 October 2026 · Owner: founder · Status: binding for phases 1–5. Sources: `scope_prd_v1_2_frozen.md` (§2, §5, §6.3, §7.2, Appendix A), `services/research/library/b2.py` (docstring and `population_and_condition`), `services/shared/schemas/ctr_v1.py`. Rules marked **(closed here)** fill a gap the PRD leaves; the founder may overrule any of them before phase 3 starts.*

Three things count the same behaviour — the Mirror, the Journal and the research library. This page is what makes them count it once.

## 1. Trading day

- The **trading day** of a round trip is the calendar date of its **entry** in the instrument profile's timezone. Indian exchanges share IST, so a trader active on MCX and NSE gets one IST day. Other exchanges use their own timezone from their profile. (PRD §7.2, Appendix A.)
- An **eligible day** is any trading day with at least one trip in the upload. The first and last days of an upload are included and may be partial; the drawer shows the upload boundary. (Appendix A.)
- A **normal day** is the median trip count over eligible days. (Appendix A.)
- A round trip is **same-day** when its exit falls on the same calendar date as its entry, both read in the instrument profile's timezone; otherwise it is **held past the day**, whatever its size or result. "Where the money came from" ranks its best and worst five from same-day trips and states held positions on their own line; no other fact splits on this. **(closed here)** Pending the research seat's sign-off (TICKET-791). It is measured from the reconstructed trip, so it does not read the broker's order type.
- A day is **complete** when the upload contains a later trading day, or the export date is after that day. (PRD §7.2.) **(closed here)** The export date comes from the file when the adapter can read one; otherwise the trader states it on the upload form, pre-filled with the upload date, and the import records which source it came from. An upload whose export date is unknown and whose last day has no later day leaves that last day incomplete until a later upload. Dhan's export carries no date, so the upload form is the only source; until TICKET-799 the form did not ask, and every upload's last day stayed incomplete with no sign of why. `tests/unit/api/test_upload_export_date.py` holds the form to this.

**Which trades each figure reads (TICKET-1371).** Totals read every closed trade: the number of trades, gross, charges, net, the best and worst trade, the trading days and the biggest drop. Behaviour figures read same-day trades only: made money x of 100, the average win and loss, the break-even, usual size, by hour and weekday, and after a win or a loss. Home prints them side by side, and that split is intended. *Signed (TICKET-1371, comment 19424).*

**Concentration (TICKET-812).** The five worst days are measured against **gross losses**: the sum of the losing days among the five, over the sum of all losing days. **Net result is never a denominator.** A net has no floor or ceiling, because gains and losses cancel in it. Shown beside the base rate (those days among all trading days) and the rupees, as whole percentages ("about 13%"), and never rounded down to 0. A history with no losing day has no percentage. Owed to PRD Appendix A, which is not in this repo.

**The best and worst days (TICKET-1418, rikk as founder, 23 Dec 2026).** The five best and the five worst days are picked from same-day trades only (`metrics.same_day_series`), the basis Your process, Home and Your numbers read. The sorted days, the days by result, the ten-day picture, the share above and "the other days" read the same trades. A position held past the day is in none of them; one line says how many were left out and opens them. "Your result for the whole period" and the count of trading days still have every trade.

**Pairing intraday fills (TICKET-789).** When a contract's INTRADAY fills net flat on a day, they pair only with each other. Otherwise an intraday close takes that day's lots first and reaches back only when none are left, because such an order really is closing a held position. A pair that crosses days therefore always involves a DELIVERY or MARGIN fill. Every other close is FIFO.

**One trip per closing fill (TICKET-1371, F2).** A fill that closes a position is one round trip, for the whole quantity it closes. When that fill reaches back over more than one entry lot, the trip is entered when the oldest of those lots was, so a lot held from an earlier day and a lot opened the same day, closed by one fill, count as one trip held past the day. The money does not change: the trip's result is the sum over the lots it closed. *Signed (TICKET-1371, comment 19446).*

**Rounding (TICKET-1371, F4).** A trip's entry cost is its share of the lot, worked exactly; each printed figure is rounded once, to the paisa, half away from zero. *Signed (TICKET-1371, comment 19424).*

**Expiry day (TICKET-1371).** An option the exchange closes at expiry is a trade closed on its expiry date at its value that day: for a call, max(0, the underlying's close − strike); for a put, max(0, strike − the underlying's close). Where the file gives a settlement price, that price is used, and if it differs from the worked value the record notes the difference. With neither, it is left out of figures and the page says how many. *Signed (TICKET-1371, comments 19424 and 19446).*

**Size (TICKET-797).** Average size is in lots, on option trades only, at the lot size in force for that instrument on that day. Share quantities are not lots. A day with no option trade has no size to compare.

## 2. "Two straight losses" is the research library's B2 condition — one function

Verbatim from `services/research/library/b2.py`, which is the pre-registered definition:

- **Population:** round trips with **≥ 2 same-day prior round trips resolved before entry**. *Resolved* means exited before this entry (`exit_at < entry_at`); an overlapping trip does not count, however it later ends. Losses do not carry across the day boundary.
- **Condition:** the **two most recent resolved trips before entry** (by exit time) were both losses.
- A trip with net = 0 among the two most recent breaks the run. Two losses, then a win, then a trade: not in the condition. "Any two losses that day": not the condition. (Appendix A.)
- **A scratch between two losses suppresses the condition for the two trades that follow it** — verified against the function on 16 Oct 2026. With loss, scratch, loss, trade: the third trip's two most recent resolved priors are the scratch and the first loss, and the fourth's are the second loss and the scratch, so neither is in the condition. Both are in the population. (`tests/unit/shared/test_b2_condition.py::test_a_scratch_trade_between_two_losses_breaks_the_run`.)
- **Not down (TICKET-836):** a round trip that is in neither group of Table 1 on the down fact page. It is outside the population above, so fewer than two same-day prior round trips had resolved before its entry. It is the third row of Table 1, with the same columns as the other two (trades, net, average), counted from the same trips. The condition is the first row, the comparison (in the population, not the condition) is the second. Condition + comparison + not down = every round trip the table is counted from.

**The function** is `population_and_condition(obs)`, today in `services/research/library/b2.py`, moved byte-for-byte in phase 1 to `services/shared/conditions/b2_condition.py` and imported from there by the research module. The Mirror (§6.3), the Journal (§7.4) and the research B2 test all call it and nothing else. The research test passes R in the `r` slot; the Mirror and Journal pass **net result in rupees** — the function reads only the sign, so the population and condition are identical by construction, and a unit test asserts it on the fixture.

- **Net** is gross − fees (`ctr_v1.RoundTrip.net_pnl`). When the export carries no fees, fees are zero, net equals gross, and every money figure is labelled *gross*. (PRD §5.3, Appendix A.) **(closed here)** The loss test is on this same net figure in both cases; the label changes, the arithmetic does not.
- **Win / loss:** net > 0 / net < 0. Net = 0 is neither: excluded from rate and median-by-outcome metrics, counted in totals. (Appendix A.)

## 3. Journal unit

- **Density default, per upload:** if the median eligible trading day has ≥ 2 trips, the unit is the trading day; otherwise it is per 10 trips. Recorded on the import. (PRD §2, §7.2, Appendix A.)
- **The trader's own setting overrides** from the moment it is set: `day` · `week` · `per_n_trips` with N. (PRD §7.2.)
- **(closed here)** A *week* is the ISO week (Monday–Sunday) of the trading day, in the same timezone as the day. A week is complete when the upload contains a trading day in a later week, or the export date is after the week's Sunday.
- **(closed here)** *Per N trips* groups trips in entry-time order into consecutive runs of N; a group is complete only when it holds N trips. A trailing group with fewer than N waits for a later upload. The density default's N is 10; the trader's N may be any integer ≥ 2.
- **Day-based Mirror sections (§6.1, §6.3, §6.5)** switch to their per-trade equivalents under the same density rule — fewer than two trips on the median eligible day — and only then. The threshold is a product constant, fitted to no history. (PRD §2.)

## 4. Import outcome — three states, never a fourth

The enum has exactly three values: `REJECTED`, `ACCEPTED_WITH_EXCLUSIONS`, `ACCEPTED_PARTIAL_FIELDS`. (PRD §5.3.)

- `REJECTED` when no adapter matches the header, or the format check finds no time-of-day, no prices or no quantities, or every row is rejected by the adapter. **(closed here)** on the last clause: a file with rows but zero parsable fills cannot proceed. The message names what the file appears to be, the missing field, and — from the file map — the export to send and where it lives.
- **(closed here) Precedence when both apply:** if any row or trip is excluded, the state is `ACCEPTED_WITH_EXCLUSIONS`; `ACCEPTED_PARTIAL_FIELDS` is the state only when nothing is excluded and a field some metrics need is absent. Partial fields are recorded on the import and labelled where they appear **in every accepted state** — the label does not depend on the state name.
- **(closed here) A clean file** (nothing excluded, every field present) is `ACCEPTED_WITH_EXCLUSIONS` with an exclusion count of zero, shown as "0 rows set aside". There is no fourth state.

## 5. Risk budget declaration

- Fields: value · unit (rupees or % of trading capital) · `effective_from` (trader-set, may be in the past) · `declared_at` (system time). A declaration whose `effective_from` precedes its `declared_at` is **retrospective** and the record says so. Full history kept. (PRD §5.5.)
- **(closed here)** A **% declaration requires the trading capital in rupees** as of `effective_from`; the form will not save a percentage without it, because without it no trip has a rupee denominator. The rupee value is derived at use time and labelled as derived from the percentage.
- **(closed here) The declaration in force at a trip's entry** is the one with the latest `effective_from` ≤ the trip's trading day; among equal `effective_from`, the latest `declared_at`. A trip in no declaration's range has no declared-budget denominator (`risk_unit_source = unavailable` unless a stop or premium applies).
- Day limit (TICKET-974). A day limit takes no retrospective effective_from. A declaration applies to a trading day (§1) only if its declared_at is earlier than that day's first entry. Each trading day is counted, on its whole net, against the latest such declaration, or against none. A limit set or changed after a day's first entry starts with the next trading day and never re-counts a day already begun. Where a file gives no entry time, a day on the declaration's own date is treated as already begun. The retrospective allowance above is for the per-trade risk budget only.

## 6. The Appendix A fixture — specification

Lives in `tests/fixtures/mirror_contract/`. Regenerated from code (`generate.py`, deterministic, no randomness — every trip is written out explicitly), never from a real export; a test fails if the committed output differs from a fresh regeneration (Manual §7.6: regenerate, never edit). Expected values live in `expected.json`, **written by hand from Appendix A's formulas**, never copied from program output (Manual §5.4).

Three synthetic histories:

| File | Trips | Purpose |
|---|---|---|
| `main.json` | 40 | Every Appendix A row with known answers |
| `share_positive_total.json` | small | A positive overall total with negative worst days → no percentage; the offset sentence |
| `share_over_100.json` | small | Total −100 with worst five summing to −500 → no percentage; "the other N days were net +400" |

`main.json` must contain, each with its hand-calculated answer: ≥ 6 eligible days, one with a single trip · a day whose count is several times the normal day · the share-of-total in the (0%, 100%] regime · two losses then a win then a trade (not in the condition) · a scratch trade between two losses (not in the condition) · an overlapping trip that is not resolved · a net = 0 trip (excluded from strike rate and medians, counted in totals) · an entry hour with fewer than 5 trips (small-sample flag) · a losing run that crosses a day boundary · trips carrying each `risk_unit_source` value the product can write (`declared_budget`, `defined_stop`, `premium_paid`, `unavailable`) · a median-holding-time ratio that is defined, and the case where one median is zero ("—").

The three duplicate fixtures (repeated legitimate fills · a duplicated block · an overlapping re-export) are raw-file fixtures and live in `data/fixtures/duplicates/`; they test ingestion, not the Mirror.

## 7. Product constants named here

density threshold = 2 trips on the median eligible day · Journal surface = latest 5 · WTP floor = second upload or 14 days · WTP price = ₹500 placeholder · default N = 10. All in one module, each with its argument; changed by the kickoff, never fitted to a history. (PRD §13.4, §14.)

**Under the WTP trigger (TICKET-1185, from Pawan's ruling on 1158, 5 Dec 2026).** The trigger is unchanged. Two rules sit beside it, argued in the same module (`WTP_SKIPS_WORST_DAY_TO_DATE`, `WTP_STORES_DAY_NET_SIGN`):

- **Never on his worst day to date.** The question is never asked on a Journal that shows his worst day to date by net: of his trading days up to and including that Journal's day, the one with the lowest day net (the sum of its trades' nets, as the worst-days chart counts it); on a tie, the earlier day is the worst. A later, worse day does not change it. That Journal is passed over without being marked as the one that asked, and the question falls to the next eligible Journal he opens.
- **The day's net sign is stored with each answer**, in `wtp_answer.day_net_sign`: 1 for a day that made money, -1 for one that lost, 0 for flat, empty where none of his trades on the day could be read and on answers given before it existed.

## 8. The math of your trading

Strike rate and hold time as one fact, per book, on same-day trades only (section 1). A book is `metrics.trade_book`; a year is the year of the trading day.

- **Win rate:** winners ÷ (winners + losers). A level trade is in the book's count and in neither side.
- **Break-even win rate:** average loser ÷ (average winner + average loser).
- **Average winner needed:** average loser × losers ÷ winners. The same identity solved for the winner: put it in the line above and the answer is the win rate.
- **More winners:** the break-even win rate × (winners + losers) − winners, to the nearest whole trade and never below one while the book is short. None when winners made at least what losers lost.
- **Medians** of rupees and of minutes are each worked out on their own. They describe no single trade.
- **Populations (TICKET-1371).** The win rate, the average win and loss, the break-even, usual size, the by-hour and by-weekday figures and the after-a-win-or-loss figures read same-day trades only (section 1); the totals Home prints beside them (trades, gross, charges, net, best and worst, the biggest drop) read every closed trade. *Signed (TICKET-1371, comment 19424).*
- **One side only (TICKET-1448).** A side with at least one trade shows its average and a side with none shows no figure, while win size against loss size, the break-even and every other figure that needs both sides stay hidden until both exist. *Awaiting rikk's signature.*
- **Minimum:** a book row, or a year of one, with fewer than 30 same-day trades is `INSUFFICIENT_SAMPLE`, "not enough trades to say", and carries no figure but its count. 30 is the framework's standard n_min.
- **Biggest losers:** losses past ₹1,000, not at it, against the book's other losers. **Closed quickly:** within five minutes, five included. **Top winners:** the biggest tenth, rounded up.

## 9. Previous result, and the random sets it is set against (TICKET-919)

Two figures for each book on the hiding page, on same-day trades only (section 1): after a win, and after a loss. A book is `metrics.trade_book`.

- **Previous result:** of the same-day trades closed before this one was opened that day, the one closed last. Closed before means its exit is strictly earlier than this entry, so a trade still open never counts, however it ends, and nothing carries across the day boundary. It is read across all books (founder, 24 Nov 2026, TICKET-918). A trade with none is in neither figure, and in no random set.
- **Win / loss / level:** the previous trade's result **before charges** is above, below or equal to zero (founder, 24 Nov 2026, TICKET-918). A trade after a level result is in neither figure. Only the label reads the result before charges: the figures themselves, and every sum below, are **after charges** (net, section 2).
- **On the record:** the net of every trade in the book after a win, and of every trade after a loss. A book with no trade in a state has no row for it.
- **Only what was known then:** a trade in a state counts when the earlier trades in that state in the book, exited before its entry, number `THEN_MINIMUM` = 30 or more and are down overall, below zero after charges. The earlier trades are from any day, not that day alone. The 30 is the framework's `minimums.condition` (`framework_v1.yaml`, marked arbitrary there), reused; its use as this warm-up is new, and arbitrary (founder, 16 Nov 2026). While no trade has that many earlier ones there is no second figure, and nothing to set it against.
- **The null:** random sets of the same size as the figure's, drawn without replacement from the book's trades that have a previous result, level ones included. `DRAWS` = 10,000 sets and `SEED` = 20260302, both `b2_shuffle`'s own. The band is the middle 95% of the sets' net sums (`BAND` = 2.5 and 97.5, percentiles). A figure on the band's end is inside it.
- **The chance line**, "Can't be told apart from chance.", is written only from that comparison, when the figure is inside its band. It is never written for a set of none or for the whole pool (review, 24 Nov 2026), where one set alone has that size, or when the band is one value, its two ends exactly equal (founder, 24 Nov 2026): nothing was compared. It counts random sets. It is not a finding, and promotes nothing.
- **Prior trip (B1, TICKET-1083):** for a same-day trip, the latest trip that closed strictly before this one opened, on the same trading day: `exit_ts < entry_ts`, and among those the one with the latest `exit_ts`; ties go to the higher trip id (`max` of `(exit_ts, trip_id)`). A trip still open never counts, however it ends, and nothing carries across the day boundary. The code (`metrics.next_trades`) calls it the previous trade. B1 takes one observation per prior trip: the first trip opened after it closed, so a second trip opened before that one closes is not its next entry. B1 sets after a loss against after a win or a level trade, and each group needs `B1_MINIMUM` = 30, the framework's B1 row (`post_loss_latency`, `n_min: 30/30`). Production does not read the research tree: a test (`tests/unit/mirror/test_b1_minimum_framework.py`) reads the row through the product's reader and fails if the two differ.
- **(closed here)** Pending the research seat's sign-off (TICKET-919).

## 10. His usual losing day

A Journal day that lost sets its result beside his usual losing day. Settled by rikk, 3 Dec 2026. Amended by rikk as founder, 21 Dec 2026 (TICKET-1360): a day's losing result for "usual losing day" counts the trades opened and closed that day. A position held past the day isn't in the usual.

- **A day's result** is the one `mirror/metrics.py` already decides, `daily_series`: the sum of net over every trade opened that day (`WORST_DAYS_COUNT_ON = "opened"`). It is the figure the day's shape ("finished …") prints. The best and worst days read same-day trades only (section 1, TICKET-1418), so on a day he opened a position he held, their figure is without it. A trade held past the day counts on the day it was opened. The Journal sets this result, as it is, beside the usual.
- **The days the usual is taken over** are each day's result over the trades opened and closed that day (`metrics.losing_days`, over `same_day_trips`). A position held past the day isn't in the usual. Held positions stay visible: still on the Journal's day and in the held-overnight figures, just not in this one median. The Journal and Your process take the usual from the one function (`metrics.usual_of_or_none`), so where both print it, it is the same figure.
- **A losing day** is a day whose result is below zero. A level day (exactly zero) is neither; a winning day is not counted.
- **His usual losing day** is the median of his losing days' results (same-day trades, above) across his record as it stands, the day being read included. An even count takes the mean of the middle two. It is printed in rupees through `Figure`, with the count of losing days beside it.
- **Minimum: 10 losing days** (`USUAL_LOSING_DAY_MINIMUM`, in `mirror/metrics.py` with its argument), on both pages, from `metrics.usual_of_or_none` (rikk, 23 Dec 2026, on #558). Below it no usual is printed: the Journal says nothing of it, and Your process's Day control gives the count of losing days and "too few for this line". A product constant, fitted to no record.
- **The five worst days are not the baseline.** They are picked by size, so a baseline drawn from them would make every other losing day look small.
- Gross where his file has no charges, as the day already says. Never set against anyone else, and never a rate or a score.

## 11. Excursion while open: MAE and MFE (TICKET-1312)

Two figures the bar-figures worker (`market/bar_figures.py`, 999) already stores for each trade, named here in desk terms:

- **Maximum adverse excursion (MAE):** how far the trade's underlying went against him while he held it: the least favourable point from the minute after his entry through his exit minute (the low when he needed it up, the high when down), set against the close of his entry minute. Written as a size, 0 or more, because the words beside it already say "against you". Stored as `against`.
- **Maximum favourable excursion (MFE):** the same for the most favourable point, 0 or more. Stored as `way`.
- **The entry minute is the reference, not part of the span.** Its close is what both are measured from; its own high and low are left out, because part of that minute passed before he was in (the rule of the 891 count, `mirror/prior_minute.py`).
- **Units:** in the underlying's points, never rupees (the ruling of 20 Nov in `bar_figures`): an option's own premium path isn't in the bars, so a rupee figure would be a would-have figure. Both are before charges.
- **A trade held overnight** reads every day it spans. **A trade with no bars,** or none the worker can measure, has neither, and its row on the day chart says why.
- **On the day chart,** each trade's row reads "Went {MAE} pts against you (MAE) and {MFE} pts your way (MFE) while open · You took {took} pts".
- **Winners beside losers:** the Execution row gives, per underlying, the median MAE and MFE of his winning trades beside his losing trades', over trades held 45 minutes or more that have both stored. **Each side needs `RATE_AT` (30) trades of its own;** a side under it gives its count and "too few", never a median, and a side with none is left out. An even count takes the mean of the middle two. Nothing says which should be larger.
- **(closed here)** Pending the research seat's sign-off (TICKET-1312).

## 12. Rule adherence and P&L on rule breaches

Defined by rikk as founder on 18 Dec 2026 (TICKET-1298, comment 18544), reversing ruling 1 of 15 Dec (no score) and R35 (no cost of a habit) for these two named figures only. Renamed to desk terms with exact formulas on 19 Dec 2026 (TICKET-1309, comment 18608, signed in 18609). Built in `services/production/rules/rule_adherence.py`, on the page "Rule adherence and P&L on rule breaches" (`/rules/kept`). Pending the research seat's sign-off: written from rikk's ruling, not yet by the research seat.

- **From his own rules only.** The rules he set by tapping (`rules/chips.py`: today's limit, most trades, losses in a row, hour, size) and the kept-or-broken check per trade in `rules/adherence.py`. A trade is governed by the newest rule of each kind declared before it opened; a rule set later never reaches back. It is never measured against rules Scope invented, never against other traders, and never names a cause.
- **Rule adherence:** of the trades governed by at least one of his rules in the period, how many kept every rule that governed them, per 100 governed trades ("Kept your rules on 82 of every 100 trades"), rounded half up to a whole number. Before 30 governed trades (`VERDICT_AT`, the framework's own minimum) it says "Not enough trades yet", with the count.
- **P&L on rule breaches:** the signed net after charges of the governed trades that broke at least one rule, in rupees. It can be a gain (a breach that made money) or a loss, so it is never called a cost, and it always shows its sign. Each trade counts at the net every other page prints for it (`scope_map.trade_nets`: after the charges his file states or Scope worked out, where it has them), so the figure is the sum of the breach rows as printed; there is no second net. Labelled "after charges" only when charges are included; where his file carries no charges and Scope has not worked them out, the same printed net is labelled "before charges", the report's own wording.
- **Each figure opens its trades.** Rule adherence and the governed count open the trade list filtered to exactly the governed trades (`/mirror/fact/risk/trades?rules=governed`); the breach P&L opens the trades that broke a rule, with the rule each broke, and the kept count the trades that kept every rule.
- **No rules set, no figure:** the page says "Set your rules to see this", with one tap to set a rule.

## 13. His max drawdown, peak to trough (TICKET-1293)

Signed by rikk, as founder, on 18 Dec 2026 (TICKET-1293, comment 18545), word for word:

**Running net:** the cumulative net after charges of his closed trips, in order of exit time (IST), over the book and period chosen. Open positions' unrealised marks are never included.

**Peak:** the highest running net reached so far. Before the first trip, the peak is 0.

**Fall from a peak:** at each closed trip, the peak so far minus the running net. **The deepest fall** is the largest of these, in rupees. Its two dates:

- **"from"**: the exit day of the trip that set the peak;
- **"to"**: the exit day of the trip at the bottom.

If two falls are equally deep, the earlier one is shown.

**Trading days below the peak:** the IST trading days on which he closed at least one trip, from the day after the peak to the day the running net first came back to that peak (or to the last day, if it hasn't).

**Back at the peak:** the exit day of the first trip after the bottom whose running net is at or above that peak. If none, "Not back at that peak yet".

**No fall:** if the running net never falls below a peak, the page says "No fall from a peak in this period".

**Desk terms (19 Dec 2026, TICKET-1309, comment 18608, signed in 18609).** On the page the deepest fall is named "Your max drawdown (peak to trough)". The trading days below the peak are said as "Time to recover: {n} trading days" once he is back at that peak, or "{n} trading days below that peak so far" while he is not, and with no fall the page says "No drawdown from a peak in this period". The maths above is unchanged.

It is the same walk as the biggest drop Home's card and What you risk already show (`metrics.biggest_drop`), so the amount and its two days are one figure on every page. `metrics.fall_from_peak` adds the days below the peak and the day back. When the peak is the start of his file (his first trades lost), "from" is the start of his file and the days below are counted from his first day.

## 14. Post-exit excursion and Exit capture

How far the price went his way after he exited, to that session's close. First named "Left on table"; renamed to the desk term Post-exit excursion on 19 Dec 2026, with Exit capture added (TICKET-1309, comment 18608, signed in 18609). The definition below is unchanged. Signed by rikk, as founder, on 18 Dec 2026 (TICKET-1297, comment 18543), reversing R35 and section W for this one named figure only. Pawan can reverse it in a sentence.

For one closed trade:

- **Which trades:** a trade closed on a session day for which Scope holds the instrument's 1-minute bars, from the minute after his exit to that session's close (the exchange's close for that instrument; NSE and BSE 15:30 IST, MCX as in Scope's session table). Scope keeps the bars of each NSE stock and of MCX crude oil's near-month future; an option, an index future (Scope keeps the index, not the future) or another contract month has no bars of its own.
- **Long trade:** (the highest bar high in that window − his exit price) × his quantity. If the price never went above his exit, it is 0.
- **Short trade:** (his exit price − the lowest bar low in that window) × his quantity, with 0 as the floor.
- **Rupees before charges,** and the page says "before charges". No extra exit's charges are estimated.
- **The window never crosses into the next session or day.** A position carried overnight counts from its final exit only.
- **No bars, no figure.** Such a trade shows "No minute bars for this trade, so nothing to show", and the page states how many trades had none (for example, expired option contracts that the price feed no longer serves).
- **The page total is the sum over the trades with a figure,** with the count of trades it covers printed beside it.
- **Words.** Label: "Post-exit excursion". Explainer: "How far the price moved in your favour after you exited, to that session's close."
- **Exit capture,** per trade and over the trades it can be said for: realised move ÷ (realised move + post-exit excursion), both in rupees before charges, said per 100 and rounded half up ("Exit capture: 59 of every 100, over 3 trades"). The realised move is the trade's result before charges. It is shown only where the realised move is 0 or more and the sum is above 0; the total is the sum of the realised moves over the sum of both, over those trades. Explainer: "Of the move in your favour from entry to that session's close, the share you had at your exit."
- **Still never:** calling it a loss, a mistake or a cost; putting it on the home dial; comparing it with other traders.

Worked out by the bar-figure job (`services/production/market/left_on_table.py`), stored on `bar_trade_figure`, and shown in its own section on "After you closed".

## 15. Cost drag, and the charges tie-out (TICKET-1314)

- **Cost drag** is the charges on the trades the charges waterfall counts, for every ₹100 of their result before charges: charges ÷ |result before charges| × 100. The result's size is used, so a loss before charges drags by its size too. There is no figure when the result before charges is 0, or when no trade's charges are known. It is printed to the paisa: ₹25.31 in charges for every ₹100.
- **The tie-out** sets a broker file's own charges beside the ones Scope works out from the published rate table, one row per charge, where the record was read from a file that states them (Dhan's Global Transactions). The file's side is every row its reader read; Scope's is every trade the record closed, priced as at import (each side one executed order). The difference is the file's figure less Scope's; within ₹1 a row reads "matches". STT and CTT are one row, and so are the exchange's transaction charge and NSE's IPFT, because the file has one column for each pair. "Other charges" has no rate of Scope's own and no difference. A position still open at the end of the file is in the file's figures and in none of Scope's closed trades, and the page says so.

## 16. Positions as he built them: a view of the trade list

The trade list can show his option trades as the positions he built (`api/leg_groups.py`). It is a view: no trade, figure or record changes, and the list without it is exactly as before.

- **Together:** option trades on the same underlying and expiry, opened on the same day within `GROUP_MINUTES` (5) of the group's last opening.
- **Adjusted:** a trade on that underlying and expiry opened later, while the group is still open (before its last close).
- **Rolled:** a trade on that underlying in a later expiry, opened within `GROUP_MINUTES` of a close of the group's current expiry; the group then carries on in the new expiry.
- A group shows when it has two or more legs, or was adjusted or rolled. Its result is the sum of its trades as each is printed. Its shape is said in words only: how many legs, how many bought and sold, adjusted, rolled. No strategy is named.
- Each trade is read by its first leg's underlying and expiry. A trade with no known expiry, a share, a future, and a trade whose times are not in his file (a day-level export) are never grouped.

## 17. Where in the option chain (TICKET-1310)

Only a single option is placed: one leg, a call (CE) or a put (PE), with its strike. A position of
several legs has no one strike, and a share or a future has none, so neither is placed.

- **The price at entry.** The underlying's price is the open of its one-minute bar for the minute
  the trade was opened (the minute is the entry time in India time, seconds dropped). With no bar
  for that minute, that day's official close of the underlying is used, and the trade is marked as
  placed from the close. With neither, the trade is not placed by strike.
- **The strike step.** Scope's data lists no strike step, so it is read from his own strikes: the
  smallest gap between two different strikes he traded on that underlying. With only one strike
  traded there, there is no step and those trades are not placed by strike.
- **Moneyness at entry.** A strike within half a step of the price, inclusive, is at the money.
  Otherwise a call is in the money when its strike is below the price and a put when its strike is
  above it; every other option is out of the money.
- **Days to expiry at entry.** Weekdays after the day he opened it, up to and including the
  contract's expiry; 0 when he opened it on the expiry day. Exchange holidays are not taken off,
  because Scope keeps no holiday list. Three rows: expiry day (0), 1–2 days, 3 days or more. The
  expiry is the one his file gives for the opening fill; with none, the trade has no row.
- **Each cell and row** gives its trades, its result after charges, and how many of 100 made money
  (wins over wins plus losses, the strike rate's own), the rate only from 30 trades (the clock's
  minimum). Counts and facts only: no cell is called better or worse.

## 18. One review across his brokers

Settled by rikk, as founder, on 18 Dec 2026 (TICKET-1280, comment 18528); the words D9-signed on TICKET-1289 (comments 18578 and 18579). Built in `mirror/across_brokers.py`, and shown on the "All my brokers" page (`api/all_brokers.py`). **(closed here)** Signed for the research seat by rikk, as founder, on 22 Dec 2026 (TICKET-1289): the paragraph and its three bullets, as written here.

A record that spans his brokers is the trips of each broker's own record, together, and nothing else. A day is one IST trading day across all his brokers: the day's result is the sum of each broker's net for that day. Each trip keeps the charges its own broker's rate table gave it when that broker's record was read; combining never works charges out again and never mixes two brokers' rates. Every book is named by its broker, "{broker} · {book}". Each broker's own review stays as it is: the combined review is an addition, not a replacement.

- **The day's result** is `daily_series` over each broker's same-day trades, together: the same rule as section 10's, so a combined day is worked out like any other, and it is the sum of each broker's own day.
- **Same-day trades, held positions on their own line.** The day, the whole and every book read same-day trades, each broker's as its own review counts them (section 1). A position held past the day is in none of them and is said on its own line, in the words his own review already uses: "N positions held past the day are not counted here." A broker whose every trade was held past the day has nothing to set apart, so its trades are counted, as its own review counts them. Each broker's charges are every trip of its own record, a held position's included, as its own review's charges are. So each combined figure is each broker's own figure, added, and added as printed: a day and a book are each broker's own trades' printed figures added (`scope_map.trade_nets` over its own record, added with `printed_sum`, as its own Your numbers adds them), and the whole is each broker's same-day result as its own review prints it, cut to the rupee once, added. A sum of two brokers' trades is never cut once, which could print a rupee no broker's own figures add to.
- **Two brokers' trips with the same id stay two trips**: each is known by its broker's key and its own id.

## A trade with its day and no time (TICKET-1304)

Some broker files give each trade only its day. Dhan Web's Global Transactions CSV (Statements & Reports, then Equity & F&O, then Global Transactions) has one row per contract per trading day: what was bought and sold that day, at their total values, with Dhan's own charges. It has no times and no single fills.

- **A row becomes up to two fills:** the day's buys at their total value, and the day's sells at theirs. A side with no quantity gives no fill, so a position bought one day and sold on another is read as it happened. Fills pair first in, first out, as every file's do.
- **Each fill carries its trading day at midnight in India.** No exchange trades at midnight, so a trade that opened and closed at exactly 00:00:00 IST has no time (`metrics.has_times`). That midnight is a marker, never shown as a time.
- **Figures that need a time of day, or the order of trades within a day, read only the trades whose times the file gave:** the clock, coming back after a trade, after two straight losses, size after a loss, how long a trade was open. Where no trade has a time, each says in one line that the file has no times, and shows no figure. Every other figure (the day's result, worst days, charges, the books, the break-even) reads every trade.
- **Charges are the file's own.** A row's charges (brokerage, GST, STT, SEBI fees, stamp duty, transaction and other charges) are added up as stated, and go to the row's buy and its sell in proportion to their values, to the paisa. A fill's charges go to the trades it belongs to, shared equally where a fill is split between trades. Nothing is estimated.
- **When the day's buy and sell come from a flat start,** the buy is taken first. The result is the same either way: the day's sells less the day's buys.
- **Both Dhan files in one record (TICKET-1317).** Dhan's trade-level file and its Global Transactions file, dropped together or one after the other, are read as one record. A day both files cover is read from the trade-level file, which has the times; that day's Global rows are set aside with their reason, counted and kept. A day only in Global keeps its day-level trades. Every fill pairs with every other, oldest first, so a position opened in one file and closed in the other is one trade.
- **A trade with one side at no time has no times.** A trade opened in the trade-level file and closed in Global (or the other way round) has one side at the day-level midnight, so its span and its order in the day aren't known: it is read as a trade with no times, by every figure that needs a time of day.
- **What a record of both files counts.** Trades only when every day in it came from the trade-level file. If any day came only from Global Transactions, the whole record counts contract-days, with the same line as a Global Transactions record, so every page of it says one noun. It is decided once per record, from the rows the record read (`outcomes.unit_of`).
- **Charges in a record of both files.** A trade whose every fill came with Dhan's own charges is priced by them. Any other trade, including one opened in one file and closed in the other, is worked out from the rate table, as a trade-level file's trades are.

## What a record counts: trades or contract-days (TICKET-1304)

Ruled by the founder on 19 Dec 2026, on the review of the Global Transactions reader. A Global Transactions row is one contract on one day, with that day's buys and sells added together, so eight round trips in one contract on one day are one row.

- **The unit is the reader's.** Each reader says what one of its lines counts (`outcomes.Adapter.unit`, `ctr/adapters/units.py`): a trade, or, for Global Transactions, a **contract-day**. It is decided once, from the reader that read the record.
- **Every figure that counts says the unit.** On a record of contract-days the noun is "contract-days" ("contract-day" for one) wherever a count is printed: counts, "N trades behind this", list captions, a table's count column, and the base of a rate. Each count carries the noun itself: the record's unit is made current where its trips are loaded (`loader.load_for`) and the page is drawn under it (`routes_identity.page`), and every count is written with `units.noun(n)` (`unit_noun(n)` in a template, or a `Figure` whose noun it is). Nothing rendered is rewritten afterwards, so his own words (a note, a journal answer, a rule's words) are printed exactly as he wrote them. A repo guard fails when a template writes "trade" or "trades" beside a count itself.
- **The rules, budget and challenge pages** count his record against a rule or a number, so they say the unit and its line too. The words of a rule ("At most 3 trades in a day") and the budget's own question ("on a single trade") are his settings, not counts of his record, and stay as written.
- **One line says why,** once per page that counts: "Your Dhan Global Transactions file gives one line per contract per day, so Scope counts contract-days here, not single trades. A Trade History file gives every trade."
- **Figures that need single trades are left out with that line:** the time of day (the clock, the minute before and after a click, when you trade, your first 30 minutes), back-in times, the after-a-loss sequence (after two straight losses, size after a loss, same way again), holding time, and losing runs. Rupee totals by day, book and month are read as usual.
- **A record of trades is unchanged:** its pages are rendered exactly as before.
