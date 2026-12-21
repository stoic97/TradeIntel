# The home standard, v1

TICKET-1219, gate lines 1 and 2. Signed by rikk as founder on 18 Dec 2026 (TICKET-1219), in place of the drafts of that morning, which were never committed. Written from the code on `main` at `4f401ab0`. Pawan can reverse any line in a sentence.

The trader this is written for: he trades derivatives actively, takes several trades a day, has a few hundred trades of history, and already knows his result from his broker.

The dial stays as the home screen (ruling 2 of 15 Dec 2026). This file says what it must do for that trader, and the rule that fills it.

## Part A: what home must do

Each line is a check a person can make on a 390 px phone, or with a trader in the room. "Today" says whether `main` passes it.

1. **Five seconds.** Shown home for five seconds and asked "what did it tell you?", he repeats one thing about his own trading that he did not know before. *Check:* with a trader in the room, on his own file. *Today:* not yet measured; the first check is the first trader showing (TICKET-1217).
2. **News to him.** The marked wedge's figure is never a figure his broker's own statement already shows (net result, charges, trade count alone). The centre's result is the one exception: it is the ground the wedges stand on. *Check:* read the marked wedge against a broker contract note. *Today:* passes. The marked wedge is one of the chapter answers (`scope_facts.hub_answers`), each a comparison the broker does not print.
3. **His, and concrete.** Every figure on home is rupees, a count, a date or a rate from his file, and names his instruments where it names any. *Check:* read every figure on the first screen; none is a score, a grade or a word for a figure. *Today:* passes. Every number goes through `Figure` (`services/production/api/figures.py`).
4. **One place to start.** Exactly one wedge is marked, and it is one tap away. Any hero screen is at most two taps from home. *Check:* count the marked wedges and the taps. *Today:* one marked wedge at most (`scope_facts.mark_first`, applied to the groups by `home_groups.groups`). Each hero screen is one tap from its wedge, and the marked group's is one tap from the "Start here" card under the dial (TICKET-1242).
5. **Almost no reading.** The first screen of a 390 px phone holds the dial, its centre and at most 40 words. No note about method, charges or rows read sits on the dial. *Check:* count the words above the fold at 390 px. *Today:* the dial carries no method notes, and no words beyond each group's name and one figure; the few words for each sit in a list under the dial. The first screen at 390 px is the dial and the "Start here" card, counted on TICKET-1242's page read.
6. **Trust without friction.** Every figure opens the trades behind it in one tap. What cannot be said is one short line. *Check:* tap every figure on home. *Today:* passes. Each wedge links its chapter fact's own list (`scope_facts._hub_opens`), and a wedge with too few trades links nothing and says so.
7. **One number to carry into tomorrow's session.** Home shows one figure he can hold in his head, read off a page that already prints it. *Check:* name the figure, then find it on its page. *Today:* the hero screens end on their numbers to remember (`heroes.REMEMBER_MOST`, three at most). Home itself shows none yet: TICKET-1245 and TICKET-1228.
8. **A reason to come back.** When new trades have arrived, home says what changed since the last reading. *Check:* upload a second file and read home. *Today:* the hero screens show each number beside the same number on the earlier reading (`heroes.with_was`). Home's "Start here" card ends on the same figure from the earlier reading, where there is one (TICKET-1242).
9. **It holds on every serious book.** Every line above is checked on T-001's book and on each ICP book as it arrives, never tuned to one. *Check:* the fixtures the tests use plus each new ICP book. *Today:* the rule below is fixed, never tuned to a book.

## Part B: the aha rule

### B1. Each wedge's figure, as `main` fills the dial today

Home's dial has one wedge per report chapter. Its figure is that chapter's answer, `scope_facts.hub_answers`. Every answer is an object the chapter's own page renders, never worked out a second way.

| Wedge | Figure | Too few trades |
|---|---|---|
| 1. Where your results came from | the five worst days, and the share of all his losses they lost (or their sum, where a share can't be shown) | fewer than five counted days: no figure, the "not enough" state |
| 2. Your patterns | how many of a hundred same-day trades made money, beside the break-even rate | the rate's own minimum (`mirror.metrics.rate_has_enough`) not met: no figure |
| 3. Your behaviour | the trades on his busiest day, against his usual day | no busiest-day story: no figure |
| 4. What we read | trades past his number, or trades that could not be sized, or that no number is set | always has an answer |

The centre is his result for the whole period, after charges where his file carries them. Otherwise it reads "before charges".

### B2. The marked wedge

Each wedge says whether its figure is worse than its own reference (`scope_facts.worse`):
- the five worst days came to less than every other day together;
- the strike rate is under the break-even rate;
- the busiest day lost.

`scope_facts.mark_first` marks the first such wedge in reading order (1, 2, 3, 4), and no other. If none is worse, no wedge is marked. A wedge in the "not enough" state is never worse.

*Assertable:* for any record, the number of marked wedges is 0 or 1. If 1, it is the lowest-numbered wedge whose `worse` is true.

### B3. A hero screen's aha

`heroes.pick_aha` picks the block with the largest gap in rupees between the two sides its own page prints, among the blocks with enough trades on both sides.
- With none, it picks the first block that compares. A story block (`in_aha=False`) tells rather than compares, so it is never the aha.
- A tie goes to the earlier block.

### B4. When the dial groups by Behaviour, Decisions, Wins and losses and Clock (TICKET-1242)

The four wedges become the four groups, in that order, and the centre becomes Basics.

| Group | Figure | Marked when |
|---|---|---|
| Behaviour | the behaviour hero screen's aha (B3) | the aha's lower side is a loss |
| Decisions | the after-loss hero screen's aha (B3) | the aha's lower side is a loss |
| Wins and losses | its hero screen's aha: a book's win rate against break-even, as the page's bar writes it (TICKET-1245) | B2's strike-rate test, on that book's rates |
| Clock | the clock hero screen's aha (B3) | the aha's lower side is a loss |

The marked wedge is the first group, in the order above, whose figure is marked by that test. This is `mark_first`'s rule, applied to groups.

**Too few trades:** a group whose aha has no block with enough trades on both sides shows its group name, no figure and one short line, "Not enough trades yet", and is never marked. Every figure opens the trades behind it, as in B1.

*Assertable:* on hand-worked fixtures (TICKET-1242, gate line 4), each wedge's figure equals the aha its own hero screen picks, and at most one wedge is marked.

## Five home screens people open every day

What each one's first screen does that Scope takes. Each is named, and was read in the app itself.

- **Apple Fitness (Activity rings).** One glance answers "how am I doing today", in a shape you learn once. Scope takes this for the dial: the same shape on every visit, one figure per wedge.
- **Strava (home feed).** It opens on your latest activity and how it compares with your own recent ones, never with strangers. Scope takes "against your own reference" for the marked wedge.
- **Google Pay / a bank app (home).** The first thing shown is the one number you came for, and every figure opens its transactions. Scope takes "every figure opens the trades behind it".
- **Duolingo (home).** It says what changed since you were last here, and gives you one thing to do now. Scope takes "a reason to come back" (Part A line 8) and the one marked wedge.
- **Whoop (today screen).** It gives one number to carry into the day, and the detail sits one tap below. Scope takes "one number to carry" (Part A line 7). It does not take the score: ruling 1 of 15 Dec.

## Open items

1. **Part A line 1:** the five-second check has not been run with a trader.
2. **Part A line 5:** the 40-word count above the fold was checked on TICKET-1242's page read, on the test fixture. It is checked again on each ICP book as it arrives.
3. **Part A line 7:** home shows no number to carry yet (TICKET-1245, TICKET-1228).
4. **Part A line 8:** home says one figure's earlier value (the Start here card), not everything that changed since the last reading. The hero screens say more (`heroes.with_was`).
5. **B4** holds on main from TICKET-1242 (`services/production/api/home_groups.py`; asserted in `tests/unit/mirror/test_heroes_on_home.py`). The centre opens "Where your money went" (`home_groups.BASICS_HREF`). Wins and losses opens its own screen (`home_groups.GROUPS`): its wedge prints that screen's aha, a book's win rate against break-even, as the bar writes it.
6. **The founder's sheet of 13 Dec** (74 calculations) is outside the repo. The screen map is drawn from the code; see `docs/product/screen_map_v1.md`.
