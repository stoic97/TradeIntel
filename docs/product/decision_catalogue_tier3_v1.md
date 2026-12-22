# The decision catalogue, tier 3: guesses he confirms with one tap, v1

TICKET-1248, gate line 1. Written to the same standard as the catalogue ([decision_list_standard_v1.md](decision_list_standard_v1.md)), with one more field for each guess: **what else the same fills could mean**. The founder signs it on TICKET-1248 once the PR is up, before any code reads it (rikk, as founder, comment 18917, 21 Dec 2026). Written from the code on `main` and from synthetic days only: no figure of a real trader's was read, and none is here.

The signed catalogue ([decision_catalogue_v1.md](decision_catalogue_v1.md)) is **not edited**. This file sits beside it; the link back to this file goes into the catalogue in TICKET-1218's own PR, with the fix to its stale header line.

## What a guess is, and what it is not

A **guess** is a question about what he meant by something his fills prove he did. The fills prove the *what*: a trade closed after three minutes, a larger size than the one before. They cannot prove the *meant*. Scope sees that an intent might be there and asks, with one tap for yes and one for no. It never says it.

- **Not a decision type.** Tier 1 types are read from the fills and listed in the catalogue. A guess has no ledger row, no label and no count. It is read from the fills only to decide *whether to ask*, and it is stored only as his tap.
- **Each guess is raised by a Tier 1 type**, and says which one (the field *Confirms*). Tier 1 is the fact; the guess is the question beside it.
- **The standard's P12 says a Tier 3 item is "named later only as a question to refuse, never listed".** This file lists guesses *as questions he may answer*, never as types, and never as a finding. That is a widening of P12's wording, made by the founder's route on TICKET-1248 (comment 18917). It is listed under *Proposals for the research seat* so P12's text can follow.
- **Few, and very sure of the rule.** The founder's words, 13 Dec 2026: "very sure and few guesses". Four are built on; one is listed and held. A sixth was weighed and refused (below).

## Rules every guess is held to

These bind the code that reads this file. Each is a test over the synthetic days the Journal's question rules are already tested on (`services/production/journal/day_questions.py`).

1. **Unconfirmed is nothing.** An unanswered guess is not counted, not shown as a fact, not stored, and not used on any other page. Asked and left alone, it leaves no row.
2. **Confirmed is his statement.** A tap, yes or no, is stored as his answer with the date he gave it, against the trade's `trip_id`, and shown only as **"you said"**: "You said: yes." A *no* is as much his answer as a *yes* and is stored and shown the same way.
3. **One answer is not a rate and not a habit.** No page counts his answers, compares them, or reads them as a pattern. They enter no check in the family and no comparison. The only reading a stored answer gets is its own line on its own day.
4. **Ask, never score.** The question never names the trade's result, and no page pairs the answer with a result (founder, 12 Nov 2026).
5. **Describe, never lead.** The question passes the Journal's own rules: no cause, no grade, no advice, no money. It uses no word for a feeling or a reason. It names the trade by what his card already names it (time, contract, side), and asks about the one thing the card cannot show.
6. **Inside the day's three taps.** A guess is one of the three, never a fourth. It takes the place of the trade's own question on the same subject (the field of `taps.ORDER` it overlaps, named per guess below) and is never asked as well as it. A day asks at most one guess.
7. **Never what a card already shows**, and never what the page already says (`day_questions.py`: the card rule and the repeated-line rule).
8. **The rule that raises it reads the fills only.** Known at the moment (P3): the question is raised after the day completes, from the trade and the trades closed before it. Cut the file at any time and a raised guess keeps its trade.
9. **No new threshold.** Every number a rule uses is a Tier 1 type's own (P7): none is added here.

## The guesses

Five, each with its field list: **Confirms** (the Tier 1 type) · **Rule from the fills** · **Alternative** (the other answer) · **What else the same fills could mean** · **The question** · **Overlaps** (the card question it replaces) · **Not raised when**.

The question is a template. Each `{…}` is filled from his own trade; nothing else varies. A trader-facing sentence here is *new copy* and needs the D9 sign-off on TICKET-1248 before the code that shows it merges.

### G1. "Was that exit one you had planned before you entered?"

- **Confirms.** T11, "Did he close it within five minutes?".
- **Rule from the fills.** A trip closed by an order, whose hold time is at most 300 seconds (`QUICK_CLOSE_SECONDS`, T11 unchanged), on a complete day. T11's label *within five minutes*, nothing added.
- **Alternative.** The exit was decided after he entered.
- **What else the same fills could mean.** An exit he had planned (a stop or a target set before entry). An exit made on the spot because the price moved or the position worried him. A trade entered to be left quickly, with no exit plan at all. A position closed because another trade was about to open, or a margin or platform reason. The fills carry no order type, so a stop cannot be told from a market order.
- **The question.** "You closed your {contract} trade at {HH:MM} {span} after you opened it. Was that exit one you had planned before you entered?" (`{span}` as `day_questions._span` writes it.)
- **Overlaps.** The trade's `exit_how` question: G1 replaces it for that trade.
- **Not raised when.** The trip was closed by the exchange (T11's *does not apply*), the day is incomplete, or the trade already has an answer in `exit_how`.

### G2. "Was that trade the same idea as the one you had just closed?"

- **Confirms.** T4, "How long did he wait before the next trade?".
- **Rule from the fills.** The first entry after a prior trip's close, same day, at most 120 seconds after that exit (`RE_ENTRY_SECONDS`, T4's reading of the scale, unchanged), and on **the same underlying** as the prior trip. A trip with no prior is not asked.
- **Alternative.** It was a separate idea.
- **What else the same fills could mean.** The same idea re-entered after a stop-out or a take-profit. A second leg of one plan, closed and opened in pieces. A different idea on the same market that happened to follow at once. A roll to another strike or expiry. The fills carry the order of the trades, not the reason for the gap.
- **The question.** "Your {contract} trade at {HH:MM} came {span} after you closed the one before it. Was it the same idea as that one?"
- **Overlaps.** The trade's `planned` question: G2 replaces it for that trade.
- **Not raised when.** The day's `back_in` question is already the day's question (one question, never two on the same gap), or the trip has no prior trip.

### G3. "Was that the size you had planned for this trade?"

- **Confirms.** T7, "Did he size up or down from the last trade?".
- **Rule from the fills.** T7's label *larger*: lots higher than the prior trip's lots, same day, sized in lots (T7's own condition and *does not apply* cases). The first such trip of the day.
- **Alternative.** The size came out otherwise than planned.
- **What else the same fills could mean.** A size set by a plan made before the day. A size built up by adding to a position in pieces, so the fills show one trip larger than the last without a choice about the size. A different lot in force that day. A size chosen on the spot. A size changed to match a different contract.
- **The question.** "Your {contract} trade at {HH:MM} was {lots} against {lots_before} in the one before it. Was that the size you had planned for it?"
- **Overlaps.** None of `taps.ORDER`. G3 takes one of the three taps on its own.
- **Not raised when.** The day's `size_up` question is already the day's question, or either trip's size is not in lots.

### G4. "Did you mean to hold that past the day when you entered it?"

- **Confirms.** T10, "Where did the trade end?".
- **Rule from the fills.** T10's label *held past the day*: an order closed the trip on a later date than its entry, in the instrument's zone (definitions section 1, unchanged). Not *held to expiry* and not *still open*.
- **Alternative.** It was meant to close the same day.
- **What else the same fills could mean.** A carry planned from the entry. A trade meant for the day that he could not or did not close in time. A position left open to see what the next session did. A trade carried because its exit price was not reached. The fills show the dates, never the plan.
- **The question.** "You opened your {contract} trade on {date} and closed it on {date}. Did you mean to hold it past the day when you entered it?"
- **Overlaps.** None of `taps.ORDER`.
- **Not raised when.** The trip was held to expiry or is still open (no order closed it), or its entry day has no question slot left.

### G5. "Was that a second entry in the same trade, or a new one?"

- **Confirms.** T9, "What did this order do to an open position?".
- **Rule from the fills.** T9's label *added*: an order, as P6 defines one, on the same contract and side as an open position. A fill-level reader of orders is needed and **does not exist in the Mirror today** (T9's *Function today*).
- **Alternative.** It was a new trade, entered while the first was still open.
- **What else the same fills could mean.** The same trade built in parts to a plan. A second trade on the same contract, on a fresh idea. An addition made because the price moved against him. An addition made because it moved for him. The fills show an added order and its price against the open lots' average cost, never why.
- **The question.** "At {HH:MM} you bought more of the {contract} you already held. Was that a second entry in the same trade, or a new one?" (the wording follows `side`: "sold more of").
- **Not built until** a reader of orders and open quantity exists (the catalogue's T9 *Function today* says what is missing). It is listed so the first signature covers its rule and its question, and is raised by no Journal day until then. The question never says the price was worse than the open lots' cost, and never says "averaging down": the word names a cost, and *added at a loss* stays T9's count (the catalogue's *Do not*).

## Weighed and refused

- **"Did you change your view?" on T3 (the other way).** The fills show a call after a put on the same underlying. The question is a verdict on a view wearing a question mark, and its yes carries a cause by construction. Refused; T3 stays a count.
- **Anything about a feeling or a cause.** Tilt, revenge, fear, discipline, a lesson. Never asked, never guessed: it is the standard's Tier 3 *a question to refuse* (P12), unchanged.
- **Anything that depends on a market price.** Whether an exit was early, whether the stop was well placed. Tier 2, and not a guess either.

## What this file changes, and what it does not

- Changes nothing in `framework_v1.yaml`, `services/research/library/`, `definitions_v1.md` or the signed catalogue and standard. A guess has no place in the one gate: its answers enter no comparison, so the family's length is unchanged (P8, P9).
- Adds no threshold (P7): G1 uses T11's 300 seconds, G2 uses T4's 120 seconds, G3 and G4 use none.
- The Journal reads this file through the same one-rule discipline as the catalogue (P2): the rule that raises a guess is T-type's own function, not a copy. Until TICKET-1234's ledger lands, the code reads the Tier 1 type from the fills as TICKET-1240's stand-in does, and stores **only his tap**; when the ledger lands, a follow-up moves both onto ledger rows (rikk, 21 Dec 2026).

## Proposals for the research seat

1. **P12's wording.** It says Tier 3 is "never listed". This file lists guesses as questions to him. Either amend P12 to say a guess may be listed as a question and never as a type, or record this file as the one place a guess is written down.
2. **G2's "same underlying".** T4 has no same-underlying cut today. If a cut by underlying should be a context field of the catalogue, say so; until then G2 reads it from the contract fields T2 already uses.
3. **How long a stored answer may stand.** Whether an answer from a past day may still be shown as "you said" on a later view of that day, or only on its own day. This file says only on its own day's page; a wider reading is the founder's.
