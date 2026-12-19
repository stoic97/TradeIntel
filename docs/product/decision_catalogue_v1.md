# The decision catalogue, v1

TICKET-1218, gate line 2. **Draft for signature.** Pawan signs the standard first ([decision_list_standard_v1.md](decision_list_standard_v1.md)), then this list, in comments on TICKET-1218, and the second signature is dated before the decision trial (TICKET-1220) runs on a real tradebook. The definitions it reuses are the research seat's to sign. Written from the code on `main` at `e20155e9` and from synthetic books only: no figure of a real trader's was read, and none is here.

Each entry carries the twelve properties' fields in this order: name, definition, dimension, moment and what is known then, alternative, opportunities, labels (with *does not apply*), thresholds, population and condition and place in the gate, money, book and size, the function that counts it today or **gap**, and tier. The ledger row's `trip_id`s and `fill_id`s (P12) are the same for every type, so they are stated once, below.

## Shared terms, taken unchanged

- **Trading day, same-day, held past the day, complete day:** `docs/product/definitions_v1.md` section 1. A trade is on the day of its entry, in the instrument's zone.
- **Prior trip:** definitions section 9 (B1, TICKET-1083): for a trip, the latest trip **the same trading day** with `exit_ts < entry_ts` of this one, ties on exit to the higher trip id. A trip still open never counts. Nothing carries across the day. The code is `previous_result.previous_of` and `r2_condition.last_resolved`; the Mirror's name for it is `metrics.next_trades`'s previous trade.
- **Previous result:** the prior trip's result is a **win**, **loss** or **level** by its result **before charges** (definitions section 9, TICKET-918, founder 24 Nov 2026). Read across all his books. A trip with no prior trip has no previous result.
- **B2 state at an entry:** definitions section 2, `b2_condition.population_and_condition`: *in the population* with at least two same-day prior trips resolved before the entry; *in the condition* when the two most recent were both losses (net below zero, after charges); *not down* (outside the population) otherwise. A scratch among the two breaks the run.
- **Position:** `services/shared/positions.py`, legs linked within 180 s. The Mirror's `Trip` is a trip or a position of several legs.
- **Result of a trade:** after charges, `RoundTrip.net_pnl` (definitions section 2). Gross, and labelled so, where the file has no charges.

**Every ledger row carries** the `trip_id`s of the trade (the `position_id` where legs link) and the `fill_id`s of its decision's own fills (P12). A type read at a flat moment (T1) carries the closing trade's ids and, where it traded again, the next entry's.

**Time resolution.** All types need a time of day on every fill: a file without one is `REJECTED` at import (definitions section 4), so no type is read on one. Types that need the second say so. A file whose every fill falls on a whole minute is a **minute file**.

## Context fields (what he did next, read after a result)

The ticket's sixth dimension, *what he did next*, is not a partition of its own. It is the types below read **after something**. These contexts are the "after something", and each is known at the moment. Any type can be cut by any of them; a cut is a count, and a comparison of the cut groups is read by the gate only where its type says so.

| Context | Rule | Source |
|---|---|---|
| Previous result | win, loss, level, or none (first of the day) | definitions section 9 |
| B2 state | in the condition, in the comparison, not down | definitions section 2, B2 |
| Trade number | 1, 2, 3, 4, 5 or more: 1 plus the same-day trips entered strictly earlier | B5, spec A.2 |
| Entry hour | the hour of the entry in the instrument's zone | `clocks_by_book` |
| Result of the day so far | the net of the day's trips resolved before the moment, below, at or above zero | `daily_series`, as of the moment |

*Not a context, and why:* "the day after a big day" and "above his usual size" are described under *Counted today, not listed*, because they fail P3 as written.

## The types

Eleven types in five dimensions. A type's labels are its partition (P5).

### Dimension 1. Whether to trade on

#### T1. "Did he trade again, or stop?"

- **Definition.** A **flat moment** is the exit of a trip (or position) after which no trip of his is open in any book, on a complete day. At a flat moment he **traded again** if a trip is entered later the same trading day, and **stopped** if none is.
- **Moment, and what is known then.** The flat moment, which is the last exit's timestamp. Known: every fill before it and the trips resolved before it. Completed: when the day completes (the answer is "nothing more that day"), by P3's rule.
- **Alternative.** Entering another trade that day, or not. Both show in the file.
- **Opportunities.** Every flat moment on a complete day with at least `L` minutes of the instrument's session left. Counted from the trips and the profile's `session_end`.
- **Labels.** *Traded again* · *stopped* · *does not apply, too near the close* (fewer than `L` minutes left) · *does not apply, day incomplete* (definitions section 1).
- **Thresholds.** `L` = 60 minutes. Reason: stopping inside the last hour is the close making the choice; the hour is the grain the product already counts time in (`clocks_by_book`). `arbitrary`. Neighbours: 30 and 90.
- **Population and condition; gate.** **Count only.** "Of n flat moments after a loss, he traded again at k." The context *B2 state* at the moment is B2's rule applied to a probe entry one second after the exit (the same `population_and_condition` call on the day's trips plus one probe trip with no result), and the catalogue test asserts it equals B2's label for the next real entry (P2): no closes lie between a flat moment and the next entry, so the two are the same. The comparison of what the entries *after two straight losses* came to is **B2, unchanged**, on entries, read by `post_loss_check` in `b2_shuffle.py`. T1 itself carries no chance reading.
- **Money, book, size.** Rate only. The result of the trade that made the moment is after charges for the label of context, before charges for the win/loss label, across all books.
- **Function today.** `two_straight_losses`, `post_loss_check` count the entries after two straight losses. The continue-or-stop branch: **gap**.
- **Time needed.** Whole seconds. A minute file: a flat moment and an entry in one minute are ordered by P3's strict rule, so a re-entry in the same minute reads as *stopped*; the type is **not listed** for a minute file and its flat moments are *does not apply, time too coarse*.
- **Tier.** 1.

### Dimension 2. What

Both types compare a trip with its prior trip. Both are *does not apply* on a day's first trip (no prior).

#### T2. "Which contract did he go to next?"

- **Definition.** Against the prior trip: **same contract** (symbol, expiry, option type, strike) · **same underlying and expiry and option type, another strike** · **the other side of the same underlying and expiry** (a call after a put or the reverse) · **another underlying** (`book_of`).
- **Moment.** The entry. Known: the prior trip's contract, which closed before it.
- **Alternative.** Any of the other labels at that entry.
- **Opportunities.** Every trip with a prior trip.
- **Labels.** The four above · *does not apply, no prior trip* · *does not apply, not one contract* (either trip is a position of several legs, a share, or has no single option type).
- **Thresholds.** None. The labels are exact matches on contract fields.
- **Population and condition; gate.** **Count only.** "After a loss he went back to the same strike k of n times." The reading by previous result is a count of two groups and **no chance reading**.
- **Money, book, size.** Counts; cut by book; no size.
- **Function today.** `call_or_put` and `_switches` (call-to-put and back in `run_story` and `day_story`): partly. "The same strike again" and "another strike": **gap**. **Divergence:** `_switches` compares neighbours in *entry order* on one underlying and may cross days within a run, where the prior trip is the last trip **closed** before the entry, same day. The catalogue uses the prior trip, because the definitions page and the framework's rows are written on it. The run pages' neighbour reading is listed under the proposals.
- **Time needed.** Seconds, for the prior trip's order. Minute file: as T1's rule, a trip entered in the minute another closes has no prior; counted as *does not apply, time too coarse* where the entry and the exit share the stamp.
- **Tier.** 1.

#### T3. "Did he go the same way or the other way?"

- **Definition.** Against the prior trip, the direction the **underlying** had to move for each to profit, by the one rule in `services/shared/option_direction.py` (`direction_of`): the same way, or the other.
- **Moment, alternative, opportunities.** As T2.
- **Labels.** *Same way* · *other way* · *does not apply, no prior trip* · *does not apply, no single direction* (a position with no single direction; counted, never dropped).
- **Thresholds.** None.
- **Population and condition; gate.** **Count only.**
- **Overlap with T2.** For two **bought** options of one underlying, going from a call to a put *is* going the other way, so T2's "the other side" is contained in T3's "other way" at 1.0 by construction. They **nest**: T3 is the coarser, T2's "other side" is its finer cut, and the ledger carries both labels on one row so the one fact is never counted twice. The containment is measured for the pairs that do not nest by construction (a sold option reverses the table) on the overlap book (P13 item 5) and reported.
- **Money, book, size.** Counts; across books.
- **Function today.** `next_trades` (`same_after_loss`, `other_after_loss`, `same_after_win`, `other_after_win`, `no_direction`): counted today.
- **Time needed.** As T2.
- **Tier.** 1.

### Dimension 3. When

#### T4. "How long did he wait before the next trade?"

- **Definition.** Minutes from the prior trip's exit to this entry, for the first entry after each prior trip closes (B1: one observation per prior trip). The label **is the number**, an ordered scale; no cut.
- **Moment.** The entry. Known: the prior trip's exit.
- **Alternative.** Entering sooner or later; the wait is the choice.
- **Opportunities.** Every first entry after a prior trip's close, same day.
- **Labels.** The wait in minutes · *does not apply, no prior trip* · *does not apply, not the first entry after that exit* (a second trip opened before the prior one's next entry closes).
- **Thresholds.** The Mirror's "back in within two minutes" (`RE_ENTRY_SECONDS` = 120) is a **reading of the scale**, kept for the run page: `arbitrary` (TICKET-820), neighbours 60 s and 300 s; the ruling there limits it to a count on one day in one book, and it is never a finding.
- **Population and condition; gate.** **B2's sister, B1**: population every trip with a prior trip; condition the prior trip lost; comparison the prior trip won or was level; outcome the time to the next entry; M3, N-B, minimums **30 and 30**, effect ratio at most 0.67 (`framework_v1.yaml`, library B1). B1 is in the family. Production counts its two medians and the `B1_MINIMUM` of 30 (`next_trades.back_in_enough`) but **runs no shuffle on it** (`CHECKS_RUN` holds B2 alone), so B1 stays in the family at p = 1 until it is built onto the shared shuffle. T4 changes none of that.
- **Money, book, size.** Minutes, not rupees. The prior trip is read across all books.
- **Function today.** `next_trades`, `_gaps`, `_back_in`: counted today.
- **Time needed.** Seconds; the 2-minute reading needs it. Minute file: the scale is in whole minutes and the 2-minute reading reports as a count of "within 2 minutes" with ± one-minute uncertainty, shown on the page that uses it; no ledger label changes.
- **Tier.** 1.

#### T5. "What hour did he enter?"

- **Definition.** The hour of the entry timestamp in the instrument's zone, 0 to 23.
- **Moment.** The entry. Known: the clock.
- **Alternative.** Entering in another hour.
- **Opportunities.** Every trip.
- **Labels.** The hour, 0 to 23. No *does not apply*: every trip has an entry time. A trip whose profile has no zone is not built, so there is none.
- **Thresholds.** None; the hour is a scale.
- **Population and condition; gate.** **Count only** for the hour. For MCX crude the framework has a bucket reading, **S1** (morning 09:00 to 12:00, afternoon 12:00 to 17:00, US overlap 17:00 to close; M6, N-S, 30 per bucket). T5 does not redefine it: where the instrument is MCX crude the ledger also carries S1's bucket, unchanged, and the chance reading belongs to S1 in the family, not run in production today.
- **Money, book, size.** Net per hour after charges, per book (`clocks_by_book`: a book is `trade_book`). A rate needs 30 trades in the hour (`CLOCK_MINIMUM_TRADES`); a count shows at any size.
- **Function today.** `result_by_hour`, `clocks_by_book`: counted today.
- **Time needed.** Hours: any file with a time of day.
- **Tier.** 1.

#### T6. "How far into the day was this trade?"

- **Definition.** The trade number: 1 plus the number of same-day trips entered strictly earlier. B5's buckets, unchanged: **1, 2, 3, 4, 5 or more**.
- **Moment.** The entry. Known: his own earlier entries that day.
- **Alternative.** Another trade, or none: the stop is T1's. T6 labels the trade he did take.
- **Opportunities.** Every trip.
- **Labels.** The five buckets. No *does not apply*: the first trade is trade 1. This is the "first trade of the day" the ticket names as a gap.
- **Thresholds.** B5's own bucket edges; neighbours **+1 and -1** (spec A.2: "bucket edges ±1").
- **Population and condition; gate.** **B5** (sequence decay: the nth trade of the day, outcome R; M6, N-B, 40 days, effect 0.25 R). In the family; not run in production today. T6 counts only. The day-level **B12** ("first two resolved trips of the day were losses", unit = the day, N-S) is **not** a T6 reading and is not listed: it is a comparison of days, in the family, with its own definition.
- **Money, book, size.** Counts; net per trade number after charges where shown.
- **Function today.** `day_counts` counts trips per day (against his median day, whole history: see *Counted today, not listed*). The trade number: **gap**.
- **Time needed.** Seconds for ties; equal-time entries share a number (P3). Minute file: more ties, same rule.
- **Tier.** 1.

### Dimension 4. How much

#### T7. "Did he size up or down from the last trade?"

- **Definition.** Lots of this trip against lots of the prior trip: **larger**, **same**, **smaller**.
- **Moment.** The entry. Known: the prior trip's lots.
- **Alternative.** Another size.
- **Opportunities.** Every trip with a prior trip whose size and the prior's are in lots.
- **Labels.** *Larger* · *same* · *smaller* · *does not apply, no prior trip* · *does not apply, size not in lots* (a share or ETF, or an option whose lot the profile does not give: `sized_in_lots`; it is in units).
- **Thresholds.** None: an exact comparison of whole lots.
- **Population and condition; gate.** **R12**, registered in the framework under F-Behaviour: population the trips with a prior trip (`r2_condition`); condition the prior trip lost; comparison the prior trip won; a trip after a level one is in neither; measure lots; statistic log of the ratio of the medians; two-sided; at least 50 in each group; effect at least log 1.25; Benjamini-Hochberg within F-Behaviour; same sign in both halves. `size_after_check` runs it. `R12_SIGNED` is `False`: no page calls it a finding. The labels *larger/same/smaller* are **counts only**; only R12's median comparison has a chance reading, and it is R12's.
- **Money, book, size.** **Lots**, on options and futures at the lot in force that day (definitions section 1, TICKET-797). Not rupees at risk, because TICKET-957 has not ruled the risk unit of a sold option; this stays lots until it does. Prior trip across all books.
- **Function today.** `size_after_loss`, `size_after_check`, `sized_in_lots`; the first size increase in `run_story` and `day_story` (`_size_rise`): counted today. **Divergence:** `_size_rise` compares quantities on **one instrument** in entry order, and `day_story` says it only after losses. T7 is across contracts, in lots.
- **Time needed.** Seconds.
- **Tier.** 1.

#### T8. "Did he size above his recent size?"

- **Definition.** Lots of this trip against the **median lots of his 20 most recent trips resolved before the entry**, as **R2** has it (`log(risk / trailing 20-trip median)`, spec A.2): above, equal, below. The scale is the log ratio; the label is its sign.
- **Moment.** The entry. Known: the 20 trips that exited before it, from any day.
- **Alternative.** Another size.
- **Opportunities.** Every trip with at least 20 earlier resolved trips, sized in lots.
- **Labels.** *Above* · *equal* · *below* · *does not apply, fewer than 20 earlier trips* · *does not apply, size not in lots*.
- **Thresholds.** The 20 is R2's, `inherited` from the framework's library row; neighbours 10 and 30. The window is the as-of replacement for the whole-history `usual_lots`, which cannot label a decision (P3).
- **Population and condition; gate.** **R2** (core list: prior loss against prior win or flat; M4, N-B, 30 and 30, effect log 1.25). In the family, not run. T8's labels are counts only. R2 and R12 read the same question about a loss and a size, one on the trailing median and one on the prior trip's lots; whether R12 replaces or sits beside R2 is **proposed to the research seat** below (P10 overlap).
- **Money, book, size.** Lots, as T7. Across books.
- **Function today.** `usual_lots`, `average_lots`: whole-history, a page figure only. The trailing median: **gap**.
- **Time needed.** Seconds.
- **Tier.** 1.

### Dimension 5. How he got out

#### T9. "What did this order do to an open position?"

- **Definition.** For each **order** (P6: fills of one contract, side and product in one clock second with no opposite fill between) made while that contract has an open position: **added** (same side) · **cut part** (opposite, less than the open quantity) · **closed all** (opposite, equal) · **reversed** (opposite, more: the excess opens the other way, as `_walk` flips).
- **Moment.** The order's first fill. Known: the contract's net open quantity and its average cost from the fills before it.
- **Alternative.** Any of the other three at that order. The order is the choice; the quiet branch (doing nothing) has no moment in the file and is not a label.
- **Opportunities.** Every order on a contract with an open position before it.
- **Labels.** The four above · *does not apply, opens from flat* (those orders are entries: T2 to T8 read them; counted so every order is accounted for) · *does not apply, time too coarse* (a minute file).
- **Thresholds.** The one-second order rule (P6): `arbitrary`, neighbours the exact same timestamp and 5 seconds. The *added* label has a context cut: **at a loss**, when the add's price is worse for his direction than the open lots' average cost (no threshold; any amount).
- **Population and condition; gate.** **R11** (core list, conditional on fills: condition a same-direction fill arrived while the open position was at a loss; comparison trips with no such fill; outcome the trip's final R; M1, N-B, 30 and 60, effect 0.25 R). In the family, not run. T9 counts only; the *added at a loss* cut is R11's condition and **uses it unchanged**. "Averaging down" as a count is *added at a loss*; its cost is not said (Do not).
- **Money, book, size.** Counts, and quantity in the contract's own units, signed. A partial exit's rupees are the trips it makes, after charges.
- **Function today.** **Gap in the Mirror**: `Trip` carries no fills. The fill ids are on `ctr_v1.RoundTrip.fill_ids` (entry fills then exit fills, in a list with no marker where one ends), and `reconstruct._walk` already separates the cases. A ledger that reads fills directly needs `Fill` rows with side and quantity per id: they are in the import, but no Mirror function exposes them.
- **Time needed.** Seconds. A minute file cannot separate orders in one minute, so none of its orders is labelled.
- **Tier.** 1.

#### T10. "Where did the trade end?"

- **Definition.** **Same day** (exit date equals entry date in the instrument's zone) · **held past the day** (an order closed it on a later date) · **held to expiry** (no order closed it: the exchange settled it, `held_to_expiry`).
- **Moment.** The exit. Known: the entry. Completed: at the exit.
- **Alternative.** Closing it earlier or carrying it later. Each end shows in the file.
- **Opportunities.** Every closed trip.
- **Labels.** The three above · *does not apply, still open* (positions the file never closed, `OpenPosition`: counted, never closed at an invented price) · *does not apply, settlement not known* (held to expiry with no underlying close handed in, `held_unsettled`).
- **Thresholds.** None. Same-day is definitions section 1 unchanged; its note "pending the research seat's sign-off (TICKET-791)" carries over.
- **Population and condition; gate.** **Count only.** The framework's **S6** (position held across the MCX session close, against intraday trips in the same bucket) is a different cut: a session close, not a calendar date. The two are **named apart and not merged**; their containment on the MCX synthetic book is reported (P10), and aligning them is a proposal below.
- **Money, book, size.** Net after charges. Where a trip is held to expiry its exit price comes from the underlying's close, not from a fill, and the page says so.
- **Function today.** `closed_same_day`, `held_past_day`, `same_day_trips`; `held_to_expiry` on the trip: counted today.
- **Time needed.** Dates only for the three; the zone from the profile.
- **Tier.** 1. (The settlement price for an expiring option is a market close from outside his fills; the *label* needs only the last day of the file and the expiry. Where the price is missing the label is *settlement not known*.)

#### T11. "Did he close it within five minutes?"

- **Definition.** Hold time `exit_ts - entry_ts` at most 300 seconds, five minutes included (`QUICK_CLOSE_SECONDS`).
- **Moment.** The exit. Known: the entry.
- **Alternative.** Holding longer.
- **Opportunities.** Every closed trip an order closed.
- **Labels.** *Within five minutes* · *longer* · *does not apply, closed by the exchange* (held to expiry; its hold time is a settlement time).
- **Thresholds.** `QUICK_CLOSE_SECONDS` = 300. Reason: the Mirror's own existing line (definitions section 8), `arbitrary`; neighbours 120 and 600. The scale (holding seconds) is the finer record and the ledger carries it beside the label.
- **Population and condition; gate.** **Count only.** The winners-against-losers hold ratio is **E5** in the family and its null (N-E, an exit replaced on the same price path) needs bars: Tier 2, not built. "Winners closed quickly against losers closed quickly" is a bare split of two groups and never gets a chance reading.
- **Overlap with T10.** A quick close is nearly always same-day. The two are measured (P10) and T11 is *nested in* "same day" where containment is 1.0 on the synthetic book; the ledger carries both.
- **Money, book, size.** Net after charges; per book.
- **Function today.** `_quick_closes`, `QUICK_CLOSE_SECONDS`: counted today.
- **Time needed.** Seconds. A minute file: hold times are whole minutes and 300 s is exact.
- **Tier.** 1.

## The partitions add up

| Type | Opportunities | Does not apply |
|---|---|---|
| T1 | flat moments on complete days | too near the close · day incomplete · time too coarse |
| T2, T3 | trips | no prior · not one contract / no single direction · time too coarse |
| T4 | first entries after a prior exit | no prior · not the first entry after that exit |
| T5, T6, T7, T8 | trips | T7: no prior · size not in lots. T8: fewer than 20 earlier · size not in lots |
| T9 | orders | opens from flat · time too coarse |
| T10, T11 | closed trips | T10: still open · settlement not known. T11: closed by the exchange |

For each, the catalogue test asserts **labels + does not apply = opportunities**, and that the rupees of the trips sum to the book's net (P5).

## Counted today, not listed

These are counted by the Mirror and are **not** decision types as written, because they fail the standard. Each stays a page figure. Where a replacement is in the list, it is named.

| Counted today | Fails | What replaces it |
|---|---|---|
| `day_after`, "the day after a big day" | P3: best and worst tenth of **all** days, cut from his whole history; and the day is the **exit** date, where definitions section 1 puts a trade on its **entry** date | Nothing in v1. An as-of version (the day's rank among his earlier complete days, with a warm-up) is a proposal. |
| `usual_lots`, "above his usual size" | P3: a median over every trade | T8, the trailing 20-trip median |
| `day_counts`, "trades in the day against his normal day" | P3: the median over every eligible day | T6 (the trade number) for a day's count; a "normal day as of the day" is a proposal |
| `losing_runs`, `run_story` | Not a decision: a story of a run. It is also read across days, where B2's condition stops at the day | T1, T2, T3, T4, T7 read after a loss |
| `previous_result_figures` "on the record and with only what was known then" | Fine as a page figure; its "known then" has a 30-trade warm-up and is **already as-of** | The previous-result context |
| `came_back_by_book` | A day-level count of a book's first trade; not a choice among actions | Nothing in v1 |

## What a tradebook cannot show (named, not listed)

- **A trade he did not take, a day he did not trade, a stop he considered.** The other branch is not in the file (P4). T1 sees the stop only as the absence of a later entry.
- **Why.** Anything about intent: tilt, revenge, discipline, a plan. Tier 3: a question to refuse, never a type (`framework_v1.yaml`, language).
- **Stop orders and their moves** (R7). Not in a tradebook. Conditional on an export with orders; Tier 2.
- **What the market did.** The minute before entry (`mirror/prior_minute.py`), how far the strike was from the market, what the market did after he closed, scheduled releases (S10), the volatility regime (R8, S5), exit capture (E2, E4'). Tier 2: need bars, tick data or a public calendar. Named, not built.
- **What a habit cost, or what stopping would have saved.** Never said (R35 of 12 Nov; the ruling of 19 Nov on TICKET-920).

## Thresholds in one place

| Number | Type | Reason | Provenance | Neighbours |
|---|---|---|---|---|
| `L` = 60 min left | T1 | the hour is the product's grain for time | arbitrary | 30, 90 |
| 120 s back in | T4 | the Mirror's existing line, TICKET-820 | arbitrary | 60, 300 |
| 20 trips | T8 | R2's trailing median | inherited | 10, 30 |
| one second per order | T9, P6 | the file's finest stamp | arbitrary | same exact stamp, 5 s |
| 300 s quick close | T11 | the Mirror's existing line | arbitrary | 120, 600 |
| 0.80 containment | P10 | | arbitrary | 0.70, 0.90 |
| B5 buckets 1 to 5+ | T6 | the framework's | inherited | ±1 |
| 30 and 30 (B1), 50 and 50 (R12) | T4, T7 | the framework's minimums for those rows | inherited | as the rows say |

## Proposals for the research seat

This ticket changes nothing in `framework_v1.yaml`, `services/research/library/` or `docs/product/definitions_v1.md`. These are what the catalogue would need, in order of how much each helps.

1. **R2 and R12.** The framework holds both: R2 on the core list (log of risk over the trailing 20-trip median, loss against win or flat) and R12 in F-Behaviour (lots, prior trip). Say whether R12 replaces R2 or sits beside it. P10 measures their overlap. Two checks on one behaviour cost the family twice (P9).
2. **A written reading for the run pages' neighbour rule.** `_switches`, `_gaps` and `_size_rise` read the neighbour in entry order. Either rewrite them on the prior trip, or write the neighbour rule into definitions with its own name.
3. **S6 against "held past the day".** Align them or name them apart in definitions section 1.
4. **A day-level as-of rank** for "a big day" and "a normal day", so `day_after` and `day_counts` can become context fields. Needs a warm-up and a definition.
5. **`Fill.order_id`.** Groww's file carries an exchange order id that `Fill` does not read. With it, P6's one-second order rule becomes exact. A change to the CTR schema, so a version question (ADR 001).
6. **Two look-ahead steps in `reconstruct`.** The INTRADAY pairing needs the whole day and the held-to-expiry settlement needs the file's last day. Both are named by P3's cut test. A change bumps `RECONSTRUCTION_VERSION`.
7. **Which types would join the family.** None is proposed in this version. By P9, a type joins only if it names a move he can set as a rule and its smallest findable gap is under a size that matters; the first candidates, when the seat is ready, are *T1 after a loss* (a count today) and *T9 added at a loss* (already R11). Any addition is a framework change and goes by TICKET-971.

## Assumptions held until the rulings land

- **TICKET-918** (which book a state factor reads; results before or after charges): the previous result is read across all books, by its result before charges, and every sum is after charges, as the founder's ruling of 24 Nov 2026 for the previous result says. Where a later ruling differs, the catalogue is versioned.
- **TICKET-957** (the risk unit of a sold option): no type reads size as rupees at risk. Size is lots, or quantity in units where no lot is known.
