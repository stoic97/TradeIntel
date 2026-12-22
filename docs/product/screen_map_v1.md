# The screen map, v1

TICKET-1219, gate lines 3 and 4. Signed by rikk as founder on 18 Dec 2026 (TICKET-1219). Pawan can reverse any line in a sentence.

**Source.** Every calculation Scope computes is listed from the code on `main` at `4f401ab0`. That makes 64 calculations, plus the planned ones at the end. The founder's sheet of 13 Dec (74 calculations) is kept outside the repo. Any calculation on the sheet and not in the code is added here when the sheet is shared.

The rule that fills home is in `docs/product/home_standard_v1.md`. This file says where each figure lives.

## The screens, and how he moves

- **Home: the dial and the 8 cards under it.**
  - The dial has four wedges (Behaviour, Decisions, Wins and losses, Clock) and a centre (Basics), built by TICKET-1242 (`services/production/api/home_groups.py`). The centre opens "Where your money went" (`/scope/hero/money`). Wins and losses opens its own screen (`/scope/hero/wins-and-losses`).
  - Under the dial, "Start here" opens the marked group's screen; the signed-in "/" carries the same card. The four chapters stay on home, below it.
- **Hero screens, one tap from their wedge:**
  - Scope into your clock (`/scope/hero/clock`)
  - Scope into your behaviour (`/scope/hero/behaviour`)
  - Scope into your decisions (`/scope/hero/after-loss`)
  - Where your money went (`/scope/hero/money`), one tap from home under "Your books" and from chapter 1 (TICKET-1243)
  - Your numbers to hit (TICKET-1245, planned)
- **Behind a tap:** the report's chapter and fact pages (`/mirror/chapter/<n>`, `/mirror/fact/<key>`, `services/production/api/scope_map.py`), Your numbers (`/numbers`), Your process (`/process`), the Journals, rules, challenge, budget, the factor map, the day page and the charges page.

**The 8 cards, in this order** (TICKET-1249). Each is a figure Scope already prints, two to a row on a phone:

1. Trades that made money, of a hundred (the strike rate)
2. Average winner
3. Average loser
4. Best day
5. Worst day
6. Months that made money
7. Trades a day
8. Charges paid

Cards 2 to 7 are Your numbers' six tiles (`services/production/api/numbers.py`). Card 1 is the wins-and-losses page's own rate. Card 8 is the charges page's total.

## Every calculation and its one home

| # | Calculation | Where it is computed | Home |
|---|---|---|---|
| 1 | His result for the period | `scope_facts.home_view` (centre) | Centre (Basics) |
| 2 | Result by book (options, others): the verdict sentence | `mirror.metrics.verdict` | Centre (Basics), the line under it |
| 3 | Each book on one scale | `books_chart.py` | Hero: Where your money went, block "books" (TICKET-1243). Also on home until TICKET-1242 rebuilds it |
| 4 | Trades that made money, of a hundred, against break-even | `scope_facts._answer_two` | Wins and losses wedge; card 1 |
| 5 | Average winner | `numbers.build` | Card 2 |
| 6 | Average loser | `numbers.build` | Card 3 |
| 7 | Best day | `numbers.build` | Card 4 |
| 8 | Worst day | `numbers.build` | Card 5 |
| 9 | Months that made money | `numbers.build` | Card 6 |
| 10 | Trades a day, and the busiest | `numbers.build` | Card 7 |
| 11 | Charges paid, and where they went | `charges_view.py` | Card 8; the waterfall behind a tap (Where the money went page) |
| 12 | What your tradebook has been hiding (first half against second) | `scope_facts._hidden_view` | Behind a tap (chapter 1) |
| 13 | Your five worst trading days | `scope_facts._answer_one` | Hero: Where your money went, block "days", beside the five best (TICKET-1243). Also chapter 1 |
| 14 | Share of your losses on those days | `mirror.metrics` (the share) | With 13: the line on the worst-days page |
| 15 | Best five and worst five trades | `scope_map._money_parts` | Behind a tap (Where the money came from) |
| 16 | Break-even: more per winner, or more winners | `scope_facts._break_even_lines`, `wins_gap.py` | Hero: Your numbers to hit (TICKET-1245). The wins-and-losses page until then |
| 17 | Wins and losses by book | `facts/math.html` figures | Hero: Your numbers to hit, per book (TICKET-1245) |
| 18 | Biggest losers' share, quick closes | `facts/math.html` figures | Hero: Your numbers to hit (TICKET-1245) |
| 19 | Longest losing run | `scope_facts._run_view` | Hero: Scope into your behaviour, block "run" |
| 20 | Result by the hour you opened | `scope_facts._clock_view` | Clock wedge; Hero: Scope into your clock, block "by-hour" |
| 21 | When you trade, weekday by hour | `heroes._clock_grid` | Hero: clock, block "grid" |
| 22 | Your first 30 minutes against the rest | `numbers.first_half_hour` | Hero: clock, block "first-30" |
| 23 | Held past the day against same-day (every book, shares included) | `numbers.overnight` | Hero: clock, block "overnight" |
| 24 | Your costliest hour, and costliest slot | `heroes._clock_remember` | Hero: clock, numbers to remember |
| 25 | The minute before you bought | `before_clicked.py` | Hero: Scope into your decisions, "Against the market" |
| 26 | After you clicked | `after_clicked.py` | Hero: decisions, "Against the market" |
| 27 | After two straight losses | `scope_facts` (fact "down") | Hero: decisions, block "down" |
| 28 | Your size after a loss | `scope_facts._size_view` | Hero: decisions, block "size" |
| 29 | How fast you went back in | `scope_facts._back_in_view` | Hero: decisions, block "back-in" |
| 30 | Same way again | `scope_facts._same_way_view` | Hero: decisions, block "same-way" |
| 31 | What you did after a loss (the story) | `heroes._after_loss_blocks` | Hero: decisions, its story (never the aha) |
| 32 | The day after a big day | `scope_facts._next_day_view` | Hero: behaviour, block "next-day" |
| 33 | Your busiest day | `scope_facts._busiest_story` | Behaviour wedge; Hero: behaviour, block "busiest" |
| 34 | Your days by how many trades you took | `numbers.day_trades` | Hero: behaviour, block "day-trades" |
| 35 | After you closed | `after_closed.py` | Behind a tap (chapter 3) |
| 36 | What we read | `scope_facts` (fact "unread") | Behind a tap (chapter 4) |
| 37 | Trades with a risk figure | `scope_facts` (fact "risk") | Behind a tap (chapter 4) |
| 38 | Trades past your number, or not sized | `scope_facts._answer_four` | Behind a tap (chapter 4, and the rules page) |
| 39 | What we have not told you | `scope_facts` (fact "not-told") | Behind a tap (chapter 4) |
| 40 | Results by the day you closed | `numbers.when` | Behind a tap (Your numbers) |
| 41 | Results by days left to expiry | `numbers.build` (expiry rows) | Behind a tap (Your numbers) |
| 42 | Results by book | `numbers.build` (book rows) | Behind a tap (Your numbers) |
| 43 | The calendar of daily results | `numbers.calendar` | Behind a tap (Your numbers) |
| 44 | Books with the worst share of days | `numbers.worst_books` | Behind a tap (Your numbers) |
| 45 | Positions held, count and net | `numbers.build` | Behind a tap (Your numbers) |
| 46 | His result beside a fixed deposit's interest | `numbers.build` (deposit) | Behind a tap (Your numbers) |
| 47 | Risk: worst trades against best wins, small losses, best days | `process.py` row "risk" | Behind a tap (Your process) |
| 48 | Sizing: usual and biggest sizes | `process.py` row "sizing" | Behind a tap (Your process) |
| 49 | Under drawdown: inside and outside the biggest drop | `process.py` row "drawdown" | Behind a tap (Your process) |
| 50 | Day control: days down more than his usual losing day | `process.py` row "day-control" | Behind a tap (Your process) |
| 51 | Consistency: halves, months | `process.py` row "consistency" | Behind a tap (Your process) |
| 52 | Execution: moves his way, held, gave back | `process.py` row "execution" | Behind a tap (Your process) |
| 53 | Market: the day's range | `process.py` row "market" | Behind a tap (Your process) |
| 54 | How you got here (the running result as candles) | `how_you_got_here.py` | Behind a tap (Your process) |
| 55 | Days worth a look | `days_worth_a_look.py` | Behind a tap (Journals) |
| 56 | A Journal day's figures | `services/production/journal/generate.py` | Behind a tap (Journals) |
| 57 | A Journal month's figures | `services/production/journal/month_view.py` | Behind a tap (Journals) |
| 58 | Each rule kept or broken, trade by trade | `services/production/rules/adherence.py` | Behind a tap (rules) |
| 59 | The challenge | `services/production/rules/challenge.py` | Behind a tap (challenge) |
| 60 | His budget, and trades against it | `routes_budget.py` | Behind a tap (budget) |
| 61 | His guess, and the reveal | `routes_reveal.py` | Behind a tap (open item 2) |
| 62 | The blind replay | `routes_replay.py` | Behind a tap (open item 3) |
| 63 | The factor map | `factor_map.py` | Behind a tap (account menu) |
| 64 | A day's trades on the day page | `day_chart.py` | Behind a tap (`/mirror/day/<day>`) |

Nothing is dropped. Every calculation on `main` keeps a home.

## Planned calculations and additions, with their homes

Adopted on 18 Dec 2026 (TICKET-1219, comment 18541; TICKET-1284):

| Ticket | What | Home |
|---|---|---|
| 1290 | One line under each title in Previous and Next | The report spine (`scope_map`) |
| 1291 | Trade counts on the Book filter | The report filter |
| 1292 | His days by result | The worst-days page |
| 1293 | Deepest fall from a peak | Where the money came from. #49 already holds a biggest drop on Your process: 1293 uses one definition for both |
| 1294 | How long you held | A new fact page in chapter 2 |
| 1295 | "Tap any bar to see those trades" | Every report chart |
| 1296 | "Guide me" tours | Every report page |
| 1297 | Left on table | A fact page in chapter 1, and each closed trade's page (definition: TICKET-1297, comment 18543) |
| 1298 | Discipline score and discipline cost | The rules page, beside #58 (definition: TICKET-1298, comment 18544) |
| 1299 | Labels on existing figures | On the figures they name (TICKET-1299) |

When a page here is renamed, moved or retired, each addition moves with its page.

## Pages that retire, by route

| Route | What happens | Open tickets that change only this page |
|---|---|---|
| `/` (the signed-in home, `templates/home_signed_in.html`) | **Home becomes the dial and the 8 cards.** This page's blocks stay one tap away on their own pages: Your process (`/process`), Your challenge (`/challenge`), How you got here (`/process`) and the latest Journal days (`/journals`). | TICKET-1236 (the daily check), TICKET-1201 |
| `/mirror` | Becomes the same home as `/` (one home). TICKET-1242 gives both the same "Start here" card; merging the two pages stays with TICKET-1201 and TICKET-1216. An old link still arrives. | TICKET-1216 (PR #389) |

**No report page retires.** The chapter and fact pages stay behind a tap, and the hero screens draw from them.

## Open items

1. **The founder's sheet of 74 calculations** is not in the repo. Map any of its rows that the code doesn't compute here when it is shared.
2. **The guess and the reveal (#61):** the founder's review notes 23 and 24 call them "unnecessary" and "0 value fact". Not ruled yet, so they stay behind a tap.
3. **The blind replay (#62):** stays behind a tap until it is ruled.
4. **How you got here (#54):** the founder's sheet asks "what is this?" of its candles. It stays behind a tap on Your process until it is ruled.
5. **The 8 cards' order** is this file's choice from TICKET-1249's list of basics. It is confirmed when TICKET-1249 is built.
6. **Card 8 (charges paid)** shows "before charges" on a file without charges, as the charges page does.
