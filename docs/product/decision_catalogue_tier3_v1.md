# The decision catalogue, tier 3: guesses he confirms with one tap, v1

TICKET-1248, gate line 1. Written to the same standard as the catalogue ([decision_list_standard_v1.md](decision_list_standard_v1.md)), with one more field for each guess: **what else the same fills could mean**. The founder signed it on TICKET-1248 (comment 18966, 22 Dec 2026) with four changes, made here, before any code reads it (route: comment 18917, 21 Dec 2026). Written from the code on `main` and from synthetic days only: no figure of a real trader's was read, and none is here.

The signed catalogue ([decision_catalogue_v1.md](decision_catalogue_v1.md)) is **not edited**. This file sits beside it; the link back to this file goes into the catalogue in TICKET-1218's own PR, with the fix to its stale header line.

## What a guess is, and what it is not

A **guess** is a question about what he meant by something his fills prove he did. The fills prove the *what*: a trade closed after three minutes, a larger size than the one before. They cannot prove the *meant*. Scope sees that an intent might be there and asks, with one tap for yes and one for no. It never says it.

- **Not a decision type.** Tier 1 types are read from the fills and listed in the catalogue. A guess has no ledger row, no label and no count. It is read from the fills only to decide *whether to ask*, and it is stored only as his tap.
- **Each guess is raised by a Tier 1 type**, and says which one (the field *Confirms*). Tier 1 is the fact; the guess is the question beside it.
- **The standard's P12** now says: a guess may be written down only as a question he answers with one tap (this file), never as a type, a count or a finding; a question about a feeling or a cause is refused. P12 was amended in the same PR as this file, so the two never disagree on main.
- **Few, and very sure of the rule.** The founder's words, 13 Dec 2026: "very sure and few guesses". Four guesses: three built on, one listed and held. Two were weighed and refused (below).

## Rules every guess is held to

These bind the code that reads this file. Each is a test over the synthetic days the Journal's question rules are already tested on (`services/production/journal/day_questions.py`).

1. **Unconfirmed is nothing.** An unanswered guess is not counted, not shown as a fact, not stored, and not used on any other page. Asked and left alone, it leaves no row.
2. **Confirmed is his statement.** A tap is stored as his answer with the date he gave it, against the trade's `trip_id`, and shown only as **"you said"**: "You said: yes." Every guess offers **Don't remember** beside its two answers (G2 to G4: Yes, No, Don't remember; G5: The same trade, A new one, Don't remember), as every Journal tap does (`fields.CHOICES`, `DONT_REMEMBER`). Without it a trader who does not remember is pushed into an answer that becomes "you said". A *no* and a *Don't remember* are as much his answer as a *yes*, stored and shown the same way, and *Don't remember* is left out of anything counted, as it is today. An answer shows as "you said" on **its own day's page only**.
3. **One answer is not a rate and not a habit.** No page counts his answers, compares them, or reads them as a pattern. They enter no check in the family and no comparison. The only reading a stored answer gets is its own line on its own day.
4. **Ask, never score.** The question never names the trade's result, and no page pairs the answer with a result (founder, 12 Nov 2026).
5. **Describe, never lead.** The question passes the Journal's own rules: no cause, no grade, no advice, no money. It uses no word for a feeling or a reason. It names the trade by what his card already names it (time, contract, side), and asks about the one thing the card cannot show.
6. **Inside the day's three taps.** A guess is one of the three, never a fourth. It takes the place of the trade's own question on the same subject (the field of `taps.ORDER` it overlaps, named per guess below) and is never asked as well as it. A day asks at most one guess.
7. **Never what a card already shows**, and never what the page already says (`day_questions.py`: the card rule and the repeated-line rule).
8. **The rule that raises it reads the fills only.** Known at the moment (P3): the question is raised after the day completes, from the trade and the trades closed before it. Cut the file at any time and a raised guess keeps its trade.
9. **No new threshold.** Every number a rule uses is a Tier 1 type's own (P7): none is added here.
10. **The choice of trade is not a lead.** A guess is raised on a trade by a rule that treats both directions of the thing alike where it has two (G3), so which trade is asked about never says what we suspect.

## The guesses

Four, each with its field list: **Confirms** (the Tier 1 type) · **Rule from the fills** · **Alternative** (the other answer) · **What else the same fills could mean** · **The question** · **Answers** · **Overlaps** (the card question it replaces) · **Not raised when**.

G1 (a planned exit) is not here: it is under *Weighed and refused*. The ids G2 to G5 stay as the founder's review names them. The question is a template. Each `{…}` is filled from his own trade; nothing else varies. A trader-facing sentence here is *new copy* and is signed with the Journal code's PR, not with this file (founder, 22 Dec 2026).

### G2. "Was that trade the same idea as the one you had just closed?"

- **Confirms.** T4, "How long did he wait before the next trade?".
- **Rule from the fills.** The first entry after a prior trip's close, same day, at most 120 seconds after that exit (`RE_ENTRY_SECONDS`, T4's reading of the scale, unchanged), and on **the same underlying** as the prior trip, read from the contract fields T2 already uses (symbol, expiry, option type, strike); no new context field. A trip with no prior is not asked.
- **Alternative.** It was a separate idea.
- **What else the same fills could mean.** The same idea re-entered after a stop-out or a take-profit. A second leg of one plan, closed and opened in pieces. A different idea on the same market that happened to follow at once. A roll to another strike or expiry. The fills carry the order of the trades, not the reason for the gap.
- **The question.** "Your {contract} trade at {HH:MM} came {span} after you closed the one before it. Was it the same idea as that one?"
- **Overlaps.** The trade's `planned` question: G2 replaces it for that trade.
- **Answers.** Yes · No · Don't remember.
- **Not raised when.** The day's `back_in` question is already the day's question (one question, never two on the same gap), or the trip has no prior trip.

### G3. "Was that the size you had planned for this trade?"

- **Confirms.** T7, "Did he size up or down from the last trade?".
- **Rule from the fills.** T7's label *larger* **or** *smaller*: lots different from the prior trip's lots, same day, sized in lots (T7's own condition and *does not apply* cases). The first such trip of the day. Asked on a size change in either direction, with the same sentence, because asking only when he sized up would say what we suspect by the choice of trade (rule 10).
- **Alternative.** The size came out otherwise than planned.
- **What else the same fills could mean.** A size set by a plan made before the day. A size built up or cut down by adding to or part-closing a position, so the fills show one trip different from the last without a choice about the size. A different lot in force that day. A size chosen on the spot. A size changed to match a different contract.
- **The question.** "Your {contract} trade at {HH:MM} was {lots} against {lots_before} in the one before it. Was that the size you had planned for it?"
- **Answers.** Yes · No · Don't remember.
- **Overlaps.** None of `taps.ORDER`. G3 takes one of the three taps on its own.
- **Not raised when.** The day's `size_up` question is already the day's question, or either trip's size is not in lots.

### G4. "Did you mean to hold that past the day when you entered it?"

- **Confirms.** T10, "Where did the trade end?".
- **Rule from the fills.** T10's label *held past the day*: an order closed the trip on a later date than its entry, in the instrument's zone (definitions section 1, unchanged). Not *held to expiry* and not *still open*.
- **Alternative.** It was meant to close the same day.
- **What else the same fills could mean.** A carry planned from the entry. A trade meant for the day that he could not or did not close in time. A position left open to see what the next session did. A trade carried because its exit price was not reached. The fills show the dates, never the plan.
- **The question.** "You opened your {contract} trade on {date} and closed it on {date}. Did you mean to hold it past the day when you entered it?"
- **Answers.** Yes · No · Don't remember.
- **Where asked.** On the **entry** day's Journal, once the trip has closed. The page reads the guess when it is drawn and stores nothing but his tap, so the entry day's version and read mark are untouched (TICKET-1240, gate 3).
- **Overlaps.** None of `taps.ORDER`.
- **Not raised when.** The trip was held to expiry or is still open (no order closed it), or its entry day has no question slot left.

### G5. "Was that a second entry in the same trade, or a new one?"

- **Confirms.** T9, "What did this order do to an open position?".
- **Rule from the fills.** T9's label *added*: an order, as P6 defines one, on the same contract and side as an open position. A fill-level reader of orders is needed and **does not exist in the Mirror today** (T9's *Function today*).
- **Alternative.** It was a new trade, entered while the first was still open.
- **What else the same fills could mean.** The same trade built in parts to a plan. A second trade on the same contract, on a fresh idea. An addition made because the price moved against him. An addition made because it moved for him. The fills show an added order and its price against the open lots' average cost, never why.
- **The question.** "At {HH:MM} you bought more of the {contract} you already held. Was that a second entry in the same trade, or a new one?" (the wording follows `side`: "sold more of").
- **Answers.** The same trade · A new one · Don't remember.
- **Not built until** a reader of orders and open quantity exists (the catalogue's T9 *Function today* says what is missing). It is listed so the first signature covers its rule and its question, and is raised by no Journal day until then. The question never says the price was worse than the open lots' cost, and never says "averaging down": the word names a cost, and *added at a loss* stays T9's count (the catalogue's *Do not*).

## Weighed and refused

- **"Did you change your view?" on T3 (the other way).** The fills show a call after a put on the same underlying. The question is a verdict on a view wearing a question mark, and its yes carries a cause by construction. Refused; T3 stays a count.
- **G1, "Was that exit one you had planned before you entered?" on T11.** The card's own `exit_how` question already asks it, and asks it better: "How did it end?" (At my stop / At my target / I closed it / Held to expiry / Don't remember) tells a planned exit from a decided one and keeps the stop-against-target split, which a yes or no would lose. `exit_how` stays on quick trades. Refused (founder, comment on PR 535, 22 Dec 2026).
- **Anything about a feeling or a cause.** Tilt, revenge, fear, discipline, a lesson. Never asked, never guessed: it is the standard's Tier 3 *a question to refuse* (P12), unchanged.
- **Anything that depends on a market price.** Whether an exit was early, whether the stop was well placed. Tier 2, and not a guess either.

## What this file changes, and what it does not

- Changes nothing in `framework_v1.yaml`, `services/research/library/`, `definitions_v1.md` or the signed catalogue and standard. A guess has no place in the one gate: its answers enter no comparison, so the family's length is unchanged (P8, P9).
- Adds no threshold (P7): G2 uses T4's 120 seconds; G3, G4 and G5 use none.
- The Journal reads this file through the same one-rule discipline as the catalogue (P2): the rule that raises a guess is T-type's own function, not a copy. Until TICKET-1234's ledger lands, the code reads the Tier 1 type from the fills as TICKET-1240's stand-in does, and stores **only his tap**; when the ledger lands, a follow-up moves both onto ledger rows (rikk, 21 Dec 2026).
