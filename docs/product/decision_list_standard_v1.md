# The decision list standard, v1

TICKET-1218, gate line 1. **Draft for signature.** It binds nothing until Pawan signs it in a comment on TICKET-1218, and that signature comes before any decision type is listed. The definitions it leans on are the research seat's to sign (gate lines 1 and 5). Written from the code on `main` at `e20155e9`, from synthetic books only. No figure from a real trader's file is read or used (`docs/where_things_live.md`).

The decision ledger is one row per decision a trader made, read from his fills. Everything the Decisions wedge, the decision screens and "set this as my rule" say stands on that list. This file says what a decision type must be before it may be listed. [decision_catalogue_v1.md](decision_catalogue_v1.md) lists the types and shows each one meets it.

## Words used

- **Decision type:** one question asked at one kind of moment, with a closed set of answers. "Did he trade again or stop?" is a type. "Traded again" is one of its **labels**.
- **Decision:** one moment of that kind in one file, with the label it got. One row in the ledger.
- **Moment:** the instant the choice was made, read off a fill's timestamp.
- **Context:** what was known at the moment, used to cut a type: the previous result, the day's trade count so far, the hour.
- **Result:** what the trade came to. It is measured after the moment and is never part of a label or a context.
- **Opportunity:** a moment at which the question could be asked of the file. A type's opportunities are all the moments of its kind in a file.
- **Completed:** a decision is completed when its label is known. For most types that is the moment itself. For a type whose answer is "nothing more that day" it is the end of a complete day (definitions section 1).

## The standard: thirteen properties, each with its check

Each check is a test a person or a program can run on a synthetic book. A type that fails one is not listed. "Where it is held" says who runs the check: the **catalogue test** is a test module under tests/unit, in a folder for decisions (written with the ledger, TICKET-1234), run on the synthetic books named in P13.

### P1. Read from the fills by a rule

A label is a deterministic function of the reconstructed trips (`services/production/ctr/reconstruct.py`), the positions built from them (`services/shared/positions.py`), and the declared tables: instrument profiles and the session calendar. Nothing else goes in. Intent is never inferred, and no word in a definition says why he did a thing.

*Check.* Run the labelling twice on the same fills, once in the file's order and once reversed. The labels are identical, id for id. Any label that reads a clock, a random draw other than a fixed seed, or the order of the input fails.

### P2. One behaviour, one definition, everywhere

A type that the Mirror, the Journal, `docs/product/definitions_v1.md` or the framework (`services/research/prereg/framework_v1.yaml`) already counts uses that definition unchanged and names it, by the function or the line. A type does not restate a rule in its own words and then differ from it.

*Check.* For each such type the catalogue names the function. The catalogue test runs that function and the ledger's label side by side on the synthetic books and asserts the same trips in the same group. Where two existing definitions disagree, the catalogue says so, keeps the one the definitions page or the framework signed, and lists the other as a divergence for its owner. It never merges them quietly.

### P3. Known at the click

Every decision has a moment. Its label and its context are functions only of the **information set at that moment**: fills with a timestamp strictly before it, and trips that exited strictly before it. The result is measured after it.

*Equal timestamps.* A fill at the same clock reading as the moment is not known at the moment. This is the rule B2 already uses (`exit_at < entry_at`, definitions section 2). A close and an entry in the same second are not ordered, so the entry does not see the close.

*Check (the cut test).* For each synthetic book and each cut time T at the end of a trading day, drop every fill after T and label again. Every decision completed by T keeps its label and every context field unchanged. A mid-day cut is also run on a book with no `product` column. Two reconstruction steps look past a cut today and are named as divergences in the catalogue: the INTRADAY pairing (a contract's intraday fills pair among themselves only if the day nets flat, which needs the whole day), and the settlement of an option held to expiry (which needs the file's last day).

*What fails.* A cut point worked out from his whole history: "above his usual size" (`usual_lots`, a median over every trade), "his normal day" (`day_counts`, a median over every day), "a big day" (`day_after`, the top tenth of all days). Each is allowed as a page figure. None may label a decision unless it is worked out as of the moment, from earlier trips and complete earlier days only, with a stated warm-up below which the label is "does not apply".

### P4. A stated alternative, and opportunities that can be counted

A type is listed only if another action was open to him at the moment, the catalogue names it, and **both** branches show in a tradebook. The opportunities are counted from the file, so "k of n times" is a rate with a true n. A decision whose other branch the file cannot show is not listed: a trade he did not take, a day he did not trade, a stop he thought of and never placed.

*Check.* The catalogue gives, per type, the rule that enumerates the opportunities and the labels. The catalogue test asserts that every opportunity gets exactly one label (P5) and that n equals the count of moments the rule finds.

*Why the stop branch counts but a skipped trade does not.* After he closes a trade and holds nothing, one of two things follows: another entry that day, or none. Both are in the file. A trade he thought of and did not enter leaves nothing. The first is a type; the second never is.

### P5. A partition inside each dimension

Types are grouped into dimensions of a trade's life: **whether to trade on, what, when, how much, how he got out.** (The sixth the ticket names, *what he did next*, is not a further partition: it is the other types read after a result, as a context cut, section "Context" in the catalogue.) Inside a type the labels are mutually exclusive and cover every opportunity, with an explicit **does not apply** label and its reason. Across types they can be crossed, and a type never changes another's labels.

*Check (conservation).* On each synthetic book, per type: (a) the label counts sum to the opportunity count; (b) for a type read on trips, the labels' net rupees sum to the book's net over those trips, to the paisa (`Decimal`, never float); (c) the trips in *does not apply* plus the trips labelled equal every trip the type's opportunities came from. A count or a rupee figure that cannot be added back to the book's totals fails.

### P6. From fills to decisions by a written rule

- **One order filled in pieces is one decision.** `Fill` carries no order id: the Dhan export has none, and the Groww export's id is not read into `Fill`. So the rule is on the fills themselves: fills of one contract, one side and one product are one **order** when each is in the same clock second as the one before it and no opposite-side fill of that contract lies between. Where the file has coarser stamps than a second, fills in the same stamp are one order. Neighbouring values for the trial to report: the same exact timestamp only, and a 5-second window. When `Fill` gains an exchange order id the rule becomes that id (a proposal in the catalogue).
- **Legs entered together are one decision**, by the multi-leg convention in `services/shared/positions.py` (Annex H): one bought and one sold leg of one underlying and expiry, entered within `LINK_WINDOW_SECONDS` (180 s). A position's moment is its first leg's entry, as `Position.entry_ts` has it.
- **A trip is not a decision.** `ctr_v1.RoundTrip` is a matched parcel: an order closed in two parts is two trips that cite the same entry fill. The ledger builds decisions from fills and positions, and each decision carries the ids of the trips behind it (P12).
- **Equal timestamps:** `reconstruct` sorts fills by `(ts, contract_key, side, fill_id)`; trips and positions by `(entry_ts, id)`. A tie is broken the same way every time, and a label never depends on which of two equal-time events came first (P3).
- **Each type states the time resolution it needs,** and what a coarser file does: the type's opportunities are labelled *does not apply, time too coarse* and counted, never dropped.

*Check.* Build a synthetic book with an order filled in three pieces, a position closed in two parts, two legs 61 s and 181 s apart, and two fills in one second. Assert the counts of decisions, and that the same book in reversed order gives the same decisions.

### P7. Thresholds fixed before results are seen

Every number in a definition has a stated reason that does not come from a result, a **provenance** in the framework's own words (`derived`, `literature`, `inherited`, `arbitrary`), and its **neighbouring values**, declared now, for the trial to report beside the headline figure. Where an ordered scale can stand in for a threshold, the scale is the label and any cut is a reading of it.

*Check.* Every number in the catalogue has a row in its thresholds table with a reason, a provenance and neighbours. The trial reports each type at the value and at both neighbours. A type whose sign flips at a neighbour is not called a behaviour. No threshold is changed after the trial begins; a change is a new version of the catalogue.

### P8. One gate, not a second

A type that compares two groups of trades is read by the gate production already runs (`services/shared/conditions/b2_shuffle.py`, family in `multiplicity.py`, rule in spec section 5.5a): outcomes shuffled within each day, the condition worked out again on every draw, Westfall-Young step-down over the family fixed in advance, the same sign in both halves of his own trading days, the stated minimums. A comparison that is not one of the family's checks is a **count only**, carries no chance reading, and a bare split never gets one (ruling of 19 Nov 2026 on ticket 920).

Each comparing type states its **population** (the trips it is read over) and its **condition** (the group inside it) apart, as the ticket 1054 ruling did for B2, and writes the comparison group.

*Check (on synthetic books, before a type joins the family).* (a) **The null rate.** On at least 1,000 books with nothing planted, the share with at least one finding is in [3.5%, 6.5%] (spec 5.5a.8), with the type in the family. (b) **Power.** On books with a planted gap of the size the catalogue states, the share finding it reaches the stated power, 0.80. (c) **No second shuffle.** The type calls the shared shuffle; a type that needs its own resampling unit is corrected by Holm with the same m, as 5.5a.5 says, and says so. A type that fails (a) or (b) stays a count.

*What this ticket does.* It adds no check to the family. Where a type would earn one, the catalogue proposes it for the research seat, and a proposal that would add a check is a framework change and goes by TICKET-971.

### P9. The length of the list is a cost

Every comparison added to the family lowers what each other can claim: the adjusted bar for any one check is no looser than 0.05 divided by the number of checks that can run (Bonferroni is the worst case; Westfall-Young is never weaker, and equals it when checks share no information). So a type joins the family only if it earns its place:

1. it names an action open to him (P4) and a move he could set as a rule;
2. its smallest findable gap, at the family size it would create, is below a gap that matters, stated in the catalogue;
3. it is not nested in a type already in the family (P10).

*The smallest gap the gate could find.* On a book of the size the product is built for, take 80 trading days of 5 trades, about 400 trades. B2's population is the trades with two earlier same-day trades closed, about 240, of which about 60 follow two straight losses. Gap is measured in standard deviations of net per trade, σ. With n₁ = 60 in the condition and n₀ = 180 in the comparison, a one-sided test at level α with power 0.80 finds a gap of

    MDE(α) = (z(1−α) + z(0.80)) · σ · √(1/n₁ + 1/n₀)

| Checks in the family that can run (m) | α = 0.05 / m | Gap at 60 / 180 | Gap at the minimum, 30 / 60 | Gap at 120 / 360 |
|---|---|---|---|---|
| 1 (production today) | 0.050 | 0.37 σ | 0.56 σ | 0.26 σ |
| 3 | 0.017 | 0.44 σ | 0.66 σ | 0.31 σ |
| 6 | 0.0083 | 0.48 σ | 0.72 σ | 0.34 σ |
| 12 | 0.0042 | 0.52 σ | 0.78 σ | 0.37 σ |
| 18 (the whole core list) | 0.0028 | 0.54 σ | 0.81 σ | 0.38 σ |
| 30 | 0.0017 | 0.56 σ | 0.84 σ | 0.40 σ |

Read it so: going from the one check that runs today to the whole core list of 18 raises the smallest findable gap on this book from 0.37 σ to 0.54 σ, about 46% larger, and a book at the minimum cannot see anything under 0.8 σ. The "same sign in both halves" condition costs a little more on top. A gap this large exists only where a behaviour is strong; a type that could only be found at a gap smaller than the table gives does not join. The measured power of the live gate on synthetic books is in section "Measured on synthetic books" below.

*Check.* The catalogue states, for each type it proposes for the family, its n₁ and n₀ on the reference book and the gap from the formula at the family size it would create.

### P10. No two types that are the same thing, and a habit rather than noise

*Overlap.* For two types A and B over the same opportunities, let a(A) and a(B) be the sets of decisions each labels with the label in question. The **containment** is |a(A) ∩ a(B)| / min(|a(A)|, |a(B)|). At 0.80 or more on the synthetic book, or where it is 1 by construction, the two merge or one nests in the other, and the catalogue says which. 0.80 is `arbitrary`; neighbours 0.70 and 0.90.

*A habit.* A type's rate is called a behaviour only if it holds in both halves of his own trading days (first half in date order; an odd count puts the middle day in the second half, as `halves_shuffle.first_half_size` does). The rate in each half has a Wilson 95% interval, and the two rates' difference has an interval from the day-block bootstrap. The rate is called a behaviour when that interval on the difference includes zero and each half's own count is at least 30 opportunities. Before that it is a count. (SR-007: the rate states its clustering unit. For a rate over decisions in one day, the unit is the day.)

*Check.* The catalogue test computes containment for every pair in the same dimension and for each pair the catalogue marks as related; it asserts the pairs listed as nested are nested at 1.0 on the book that is built to show it.

### P11. One meaning of "what it came to"

Per type, the catalogue states four things:

- **Money:** after charges (`RoundTrip.net_pnl`, definitions section 2) or before; a page figure that says "gross" when the file has no fees keeps saying it. Until TICKET-918 is ruled for a case, the catalogue says what it assumes. Where it is ruled it follows the ruling: the prior result's *label* is read before charges, every sum after charges (definitions section 9, founder, 24 Nov 2026).
- **Book:** the prior trade is read across all books (TICKET-918, same ruling), and the figures cut by `trade_book` are per book.
- **Size:** lots on options and futures at the lot in force; units where the contract's lot is not known and the trade is left out of lot figures; **rupees at risk** only where TICKET-957 has ruled the risk unit of a sold option. Until then no type reads size in rupees at risk for a sold option.
- **Day:** the trading day of a trade is the date of its entry in the instrument's zone (definitions section 1). A day-level figure counts a trade on the day it was opened.

*Check.* Every type has these four lines. A type that leaves one out is not listed.

### P12. Opens to its trades, and says its tier

Every ledger row carries the `trip_id`s (and `position_id` where legs link) and the `fill_id`s of the decision's own fills. Each type is in exactly one tier:

- **Tier 1, certain from the fills.** Listed in v1.
- **Tier 2, certain with market bars or a public calendar.** Named later, not built, not listed.
- **Tier 3, a guess about intent.** A guess may be written down only as a question he answers with one tap ([decision_catalogue_tier3_v1.md](decision_catalogue_tier3_v1.md)), never as a type, a count or a finding; a question about a feeling or a cause is refused.

*Check.* A row with no trip ids fails. A type that reads a price outside his fills, a bar, a release calendar or a regime label, is Tier 2 and is not in v1.

### P13. The synthetic books the checks run on

The checks above run on books made by code from a committed seed, never from a trader's file (`data/fixtures/`, `tests/fixtures/`, CONTRIBUTING). The set, to be built with the ledger: (1) a hand-built book with every case in P6; (2) a book whose labels were written out by hand from the catalogue, per type; (3) 1,000 null books of 80 days by 5 trades, nothing planted; (4) books with a planted gap of 0.3, 0.5 and 0.8 σ after two straight losses; (5) books that are built to make two types overlap. This ticket writes the standard and runs the simulation in the next section with the live gate; no code is added to the repository.

## Measured on synthetic books

Run for this ticket on the live gate (`b2_shuffle.shuffle_test`, family of 18, only B2 able to run, so its adjusted p is its own), on synthetic books of 80 days by 5 trades, net per trade drawn standard normal, a gap of the stated size planted on the trades after two straight losses, the groups worked out again on every draw. The script was run once from the scratchpad and is not committed; its seeds were fixed (1 for the null books, 2 for the planted ones) and no real file was read.

| Planted gap after two straight losses | Books | Share with a **finding** | Share finding or *worth watching* | Mean condition / comparison trades |
|---|---|---|---|---|
| none (null books) | 1,000 | **3.3%** | 3.8% | 60 / 180 |
| 0.3 σ | 300 | 43% | 44% | 66 / 174 |
| 0.4 σ | 300 | 63% | 64% | 68 / 172 |
| 0.5 σ | 300 | **81%** | 83% | 70 / 170 |
| 0.6 σ | 300 | 94% | 94% | 72 / 168 |
| 0.8 σ | 300 | 99% | 99% | 76 / 164 |

How to read it.

- **The smallest gap at 0.80 power is about 0.5 σ**, which agrees with P9's table (0.37 σ for one test at 5% and 0.54 σ at 18 checks) once the same-sign-in-both-halves condition and a draw count of 1,000 are added. The planted gap makes the condition group a little larger than the table's 60, because a loss chain makes the next trade more likely to follow two losses.
- **The null rate, 3.3%, sits 0.2 points below the lower edge of spec 5.5a.8's band [3.5%, 6.5%].** One thousand books give a standard error of 0.57 points, so this is within sampling error of the edge and on the cautious side (the gate is stricter than its nominal 5% because it also asks for the same sign in both halves). It is not a pass of 5.5a.8: that acceptance is stated for 10,000 draws and this run used 1,000. The check in P8(a) is run again, at the production draw count, when a type is added to the family. This ticket adds none.
- One thousand books and 300 books per planted gap give a standard error of about 2.9 points on a power near 0.8, so the table fixes the order of the figures and not their last digit.

## What is not in this standard

It does not say what any habit cost or what stopping would have saved (R35 of 12 Nov; the ruling of 19 Nov on ticket 920). It does not rule on the research seat's definitions: it names them. It does not build the ledger's table or pages, and it does not run the trial on a real book.

## Open points for the research seat

1. P10's 0.80 containment and the interval rule are `arbitrary` here and want the seat's sign-off or a replacement.
2. P6's one-second order rule is `arbitrary`; a `Fill.order_id` would replace it.
3. P3 names two reconstruction steps that read past a cut. They are changes to `reconstruct`, so they are engineering and research-seat matters (a change that moves a stored trip bumps `RECONSTRUCTION_VERSION`).
