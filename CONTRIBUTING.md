# Contributing to TradeIntel (the Scope app)

How a change reaches `main`. This is the short form. The full practice, with the incidents
that shaped it, is the Project document **"Scope — how a PR gets merged"** (`claude/scope_pr_merge_practice_v1.md`
in the plusEV – Scope claude.ai Project; see [docs/references.md](docs/references.md) for
access). Where the two differ, the Project document wins and this file is corrected.

## Setup

See the [README](README.md). Every command runs through `uv` (`make help` lists them); there
is nothing to activate.

Since TICKET-943 (#355), `default-groups = ["dev"]`, so a plain `uv sync` leaves out the
research packages. For a full local suite, run `uv sync --group research` first, and run the
tests with `uv run --group research python -m pytest`.

## One ticket, one branch, one PR

- Every change starts as a Jira ticket in `Plusev_Engineering` with its gate ("what must be
  true to close this"). No ticket, no branch.
- **Branch:** `<prefix>/TICKET-NNN-short-slug`, where the prefix is one of:

  | Prefix | For |
  |---|---|
  | `fix/` | a bug or a wrong read |
  | `feat/` | anything new, CI and tooling included |
  | `docs/` | documents only |
  | `refactor/` | a change that alters no behaviour |

  Not `feature/`, `screenshots/` or anything else. `methodology.md` §11 names `feature/*`; the
  merge practice the founder adopted on 4 Nov 2026 replaced it with the set above.
- **One PR closes one ticket.** If a fix needs a second ticket's worth of change, raise the
  second ticket and stack its PR on the first. Never widen the PR.
- Only the PR's own ticket key appears in its title and commits: a merged PR moves every
  ticket it names to Done.

## Commits

Conventional Commits, with the ticket id:

```
<type>(<area>): TICKET-NNN <what changed, in plain words>
```

`type` is one of `feat`, `fix`, `docs`, `refactor`, `test`, `style`, `chore`, `ci`. The first
line stays under 72 characters; the body says *why*.

**RED first.** A branch's first commit is the failing test, marked RED:
`test(<area>): TICKET-NNN RED - <what it pins>`. The fix follows as its own commit, so a
reviewer sees the test fail before it passes (SR-005). Both are kept.

**RED is not rewritten** (merge practice v1.3). A later commit never changes an assertion the RED
commit made. If the RED test was wrong, or a ruling changes the words it pins, a separate
test-only commit says so and why; a test superseded by a ruling is skipped with its assertion
unchanged and the skip reason naming the ruling.

**No WIP commits on `main`.** A branch may hold work in progress; what merges is finished.
"wip" in a subject line on `main` is a defect.

## Before review

- **Before every `git push`, run `uv run python scripts/prepush.py`** (Windows PowerShell or WSL).
  It only checks and changes nothing: commit authors on the team list
  (`scripts/prepush_authors.txt`), `origin/main` merged in, `ruff format --check .` and
  `ruff check .`, no CRLF in files you add, no new 4+ digit number or `TICKET-` key under
  `services/`. It prints one line per failure and exits 1; fix each, then push.
- **Ready** is CI's `checks` green on the PR's head after `main` is merged in (TICKET-1129).
  Merge `main` into the branch and push; once `checks` is green on that head, put the `Totals`
  line of that run and the head sha in the PR body (`N passed, M skipped` on `<sha>`). Green on
  today's `main` is the bar, not green on your branch; a line for an older head does not count.
  A full run on your own machine is not asked for. From 19 Dec 2026 this is the whole bar, once
  `main`'s `checks` has been green seven days in a row since the CI-shards merge (#324); a red
  `main` in that week restarts the seven days.
- Only until 19 Dec 2026 (and until that week is through): also run `make test` on the merged
  tree and paste its last line and the sha it ran on. A wording-only commit may run the
  affected wording tests instead and name the last full-suite sha.
- A PR that adds a migration: its revision id is one no file on `main` uses, and its
  `down_revision` is `main`'s head today. Check again after every merge of `main`; when
  another migration lands first, re-point yours before review. Never renumber or edit a
  migration already on `main`.
- A gate line the diff does not meet as written is ruled in a comment on the Jira ticket, not
  only in the PR body.
- Two tickets that change the same file are stacked or sequenced, and the PR says which.
  Stylesheet rules go next to their page's other rules, never appended at the end.
- A change to a Mirror or Journal figure comes with a hand-calculated fixture or expected
  values, written from the spec, never from program output.
- A bug fix fills the template's bug-fix line with where else it searched for the same mistake
  and how many other places had it, each fixed in the PR or named by its ticket number, because
  in December two kinds of mistake came back after being fixed.
- Screenshots go **in the PR**, dragged into its description. Never committed, never pushed to
  a branch.
- No trader data, anywhere: not in code, tests, fixtures, commits, screenshots or the PR
  (README rule 1, SR-006). Fixtures are synthetic.

## Review and merge

- **The reviewer is not the author**, and the reviewer merges. Rotation: Harshad → Megha →
  Rikk → Vishal → Harshad.
- Review is against the ticket's gate: does this diff make the gate's sentence true, and does
  a test prove it? Call out every time: a change to definitions, the consent text, the
  never-use words or an engine read ("pending research seat"); a figure over a different
  population than its sentence; any migration, deletion or storage change.
- **Merge commit, never squash, never rebase:** `gh pr merge <n> --merge --delete-branch`.
  Squashing folds the RED test into the fix and loses the proof.
- **Stacked PRs merge base first.** Write "stacked on #n" as the PR's first line, and re-point
  the top PR at `main` (`gh pr edit <top> --base main`) before merging the base.
- Never push to `main`, never force-push it, never merge your own PR.
- After any error from `gh pr merge`, check `gh pr view <n> --json state,mergedAt` before
  retrying.
- **A merge batch is tested by CI** (TICKET-1129; from 19 Dec 2026, under the same seven-day
  rule as **Ready** above). The batch's throwaway merge is pushed to a `batch/…` branch, and
  the batch merges only if `checks` passed on that commit, on the same tree `main` will get,
  with passed and skipped at the baseline as read from that run's `Totals` line. A batch whose
  diff touches `services/research`, `services/shared`, the research tests or `uv.lock` also
  waits for `research-fits` green on that commit; otherwise the fits stay a reading. The
  branch is deleted afterwards, whether the batch merged or not. A check that ran on any other
  tree does not count, and the batch stays all or nothing. Until 19 Dec the batch keeps its
  local suite run.

## Done

A ticket is **Done only when its gate is true on the running product**, not merely on
`main`. If it needs a deploy, it waits for the deploy; if it needs a re-upload or a data fix
for the trader who raised it, that is done first.

## Where tests and fixtures go

- **Tests** mirror the code: a test for `services/production/<module>/…` goes in
  `tests/unit/<module>/`; repository rules go in `tests/unit/repo/`. Nine older files sit at
  the `tests/unit/` root; leave them until their module is next worked on, then move them
  into its folder. New files never go at the root.
- **`data/fixtures/`** holds synthetic **input files in a broker's own format**: what an
  upload would be (a Dhan tradebook, a Groww orders file, the demo file, the duplicate
  pairs). Tests, scripts and the demo all read them.
- **`tests/fixtures/`** holds what only tests read: **expected values and contracts** (the
  Mirror contract, the wording reference, the dial geometry cases).
- Both are synthetic, made by hand or by code from a committed seed. Nothing derived from a
  real trader's history, ever.

## Documents cited from the code

Code and docs cite documents that live outside this repository (the PRD, the handoff, the
Developer Manual, the technical design). [docs/references.md](docs/references.md) says where
each one lives, its current version and who grants access.
