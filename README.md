# PlusEV Scope

## What Scope is

PlusEV Scope is a web app for retail traders. A trader uploads his broker's tradebook (Dhan or Groww); Scope rebuilds his trades and shows him what his own record says - the Mirror, the Journal, what he was charged - counted from his file, with nothing inferred. It runs at https://scope.plusev.in.

The same repo holds the pre-registered research engine (`services/research/`). Production never imports it (methodology Rule 5).

Formerly PlusEV-TradeDNA: the product has been named PlusEV Scope since 10 Oct 2026. The repo and the Python package keep the name `tradeintel`.

## Run it locally

You need git and [uv](https://docs.astral.sh/uv/); uv installs Python 3.11 itself. The `make` lines need a bash shell with `make`: macOS and Linux have both. Windows has no `make`, so use WSL, or a Git Bash with `make` installed, and set `PYTHONUTF8=1` once (several files are read without an explicit encoding, and Windows would read them as cp1252).

1. Install uv, once:

       curl -LsSf https://astral.sh/uv/install.sh | sh

   On Windows PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`.

2. Clone and install:

       git clone https://github.com/stoic97/TradeIntel.git
       cd TradeIntel
       uv sync              # Python 3.11, the server's list and the dev group, pinned by uv.lock
       uv sync --group research   # adds the research stack, for services/research and its tests

   `uv sync` installs the server's list and the dev group: enough for the web app and its tests.
   The research tests (tests/unit/engine, evaluation, models) need the research group as well,
   so run `uv sync --group research` before them. The server itself installs
   `uv sync --frozen --no-dev --no-group research`: `[project].dependencies` only, each with its reason in
   `pyproject.toml`. pandas and the Bayesian stack are research-only; DuckDB and pyarrow are not
   installed until the charged research runs are built (`docs/architecture/tech-stack.md`).

3. Make your local keys and paths, once:

       make .dev-env        # writes .dev-env (gitignored, never committed)

   Keep that file. Change its file key and the files you already uploaded stop decrypting.

4. Start the app:

       make run             # creates the database, then serves http://127.0.0.1:8000 with reload

   Then open http://127.0.0.1:8000/signup and sign up the way a trader does. Made-up tradebooks to upload are in `data/fixtures/` and `data/fixtures/demo/`.

   Admin route instead: `uv run python -m services.production.api.cli create-trader --help`.

5. Run the tests:

       make test            # the whole suite, to the end: the deploy check, and what CI runs

   The suite runs in parallel by default (pytest-xdist, `-n auto` in `pyproject.toml`, one worker per physical core). On a small-RAM PC use `-n 2`. For one core, add `-n 0`: `uv run python -m pytest -n 0 tests`. Where Application Control blocks xdist, even `-n 0` fails at start-up, because addopts still names `-n`; the fallback is `uv run python -m pytest -o addopts= -q tests` (no xdist, one core). On Windows run it as `uv run python -m pytest`. The pass and skip counts are the same every way.

   The count line shows a few xfailed: research results known to depend on the platform (TD-023 on macOS, TD-034 on Linux; see `docs/deferrals.md`). `make help` lists every command; `make test-fast` stops at the first failure, for local use only.

   A new page test gets its record from `tests/helpers/worlds.py`: a seeded record (a trader signed up and consented, a file uploaded, the Mirror's 40 trips) is built once per worker, and `worlds.client_from(<record>, engine)` gives the test a signed-in client on its own copy. It does not build its own app or client, sign up, consent or post the demo; `tests/unit/repo/test_tests_use_shared_records.py` refuses a new file that does, and its list of older files only shrinks.

## What each test cost: the timing ledger

One switch, the environment variable `TEST_TIMING_LEDGER`, names the file to write. It is off by default, and off it records nothing.

    make test-timing                                      # make test, writing out/timing_ledger.json
    TEST_TIMING_LEDGER=out/timing_ledger.json uv run pytest tests/unit/api     # any run

On Windows PowerShell, set it for the session and remove it after:

    $env:TEST_TIMING_LEDGER = "out/timing_ledger.json"
    uv run pytest tests/unit/api
    Remove-Item Env:TEST_TIMING_LEDGER

`out/` is gitignored. The run ends by printing a table: seconds by phase, seconds by test folder, the 30 slowest tests, the 30 slowest setups, and CPU seconds against wall time. To print it again from a file: `uv run python -m tests.helpers.timing_ledger out/timing_ledger.json`.

CI's `checks` job writes the file on every run, puts the table in the job summary, and uploads the file as the artifact `timing-ledger`.

**"Before and after" on a speed ticket means this file:** one from before the change and one from after, from the same kind of machine and the same test selection.

Reading the JSON:

- `tests`: one row per test, with `setup_`, `test_` and `teardown_` times, each in `_wall` and `_cpu` seconds. `null` is a phase that never ran, such as a skipped test's `test_`.
- `collection`: the time to collect the tests. With several processes (`-n`, if you have pytest-xdist; the repo does not depend on it), `wall` is the slowest process's, `cpu` is the sum, and `processes` has each one.
- `run`: `wall` runs from pytest's configure to the end of the run, so it leaves out Python's start and the imports before it. `cpu` is collection plus every test phase.
- CPU is the test process's own (`time.process_time()`). It does not include programs a test starts, so a test that waits on a subprocess shows far more wall than CPU. With several processes, the phase and folder seconds add up across processes and can exceed the run's wall time.

**The time budget.** `tests/time_budget.toml` holds two numbers, both in CPU seconds and never wall time: the whole run's (`run.cpu` in the ledger) and the most any one test may take (its setup, test and teardown together), plus the `tolerance` for runner noise, a share above either number that still passes. `uv run python -m tests.helpers.time_budget out/timing_ledger.json` reads a ledger against it, prints what went over and the ten tests that cost most, and exits 1 when anything is over. CI's `checks` job writes that report to the job summary after the timing table; for now the step never fails the job (it starts failing once five green runs of main are on the ticket). The budget only tightens: lower a number freely, but raising one needs a new `[[change]]` line in the file, dated, saying why and carrying the new number, and `tests/unit/repo/test_time_budget_only_tightens.py` refuses a raise without it.

## Layout

Layout follows `docs/methodology.md` section 5. A folder is created when its first file exists, not before. **Current methodology stage: 0** (see the activation table at the top of that document).

| Folder | What |
|---|---|
| `services/production/` | The Scope app. It may not import `services/research/` |
| `services/production/accounts/` | Passwords (argon2id), sessions and CSRF; the consent text and its ledger; deletion that executes |
| `services/production/api/` | The FastAPI app: `app.py`, `cli.py`, the `routes_*.py` pages, `/admin`, `templates/` (Jinja) and `static/` |
| `services/production/charges/` | What a trade was charged: statutory rates as a dated, append-only table (`rates.yaml`), brokerage presets (`brokerage.yaml`), the computation |
| `services/production/ctr/` | Broker export -> Canonical Trade Record: one adapter per broker (`adapters/`), the import pipeline (`intake/`), instrument profiles (`profiles/`), fills -> round trips (`reconstruct.py`) |
| `services/production/db/` | The product tables (`models.py`), the engine, session and migration runner, and the column types |
| `services/production/eligibility/` | Which checks a history can support, and which it cannot |
| `services/production/journal/` | The Journal: its fields, periods and prose, and which five he sees |
| `services/production/market/` | Market data on the server: the Fyers connection for market data only (`fyers.py`), the day's token handled like a key (`token.py`), and the timer-run `cli market-sync` that keeps each series current (`sync.py`) |
| `services/production/notify/` | Email Scope sends a trader he asked for: the opt-in "Your day is in" email (`day_in.py`), its switch and when it goes |
| `services/production/mirror/` | The Mirror: `metrics.py` is the one place each figure is decided; the loader, the guess before the reveal, chapter feedback |
| `services/production/prices/` | Price-series layer: one 1-minute series per underlying (`underlyings.yaml`) |
| `services/production/replay/` | Blind replay: his real entries mixed with random moments, the result hidden |
| `services/production/rules/` | Rules a trader sets by tapping, and whether he kept them |
| `services/research/` | Pre-registered research. Production never imports it, and the server does not install its packages |
| `services/research/engine/` | Promotion evidence and the four zones (Research Spec sections 4.6, 5.2) |
| `services/research/evaluation/` | Null rate, simulation-based calibration, the finding bar; `synthetic/` is corpus A (`docs/phase0/corpus-a.md`) |
| `services/research/library/` | The pre-registered tests; `b2.py` (post-loss expectancy) is the template for every test |
| `services/research/models/` | Shared fitting machinery, M1's conjugate core, the ADR-006 benchmark record |
| `services/research/prereg/` | `framework_v1.yaml`, the pre-registered framework (+ `.sha256` once locked at kickoff) |
| `services/shared/` | What production and research both use: the only place both may reach |
| `services/shared/conditions/` | The B2 condition, defined once; B2's shuffle test; the halves shuffle for the plain-counts page |
| `services/shared/market/` | Market calendars as data: exchange closures, MCX part sessions |
| `services/shared/prereg/` | The pre-registered framework, read by the product (eligibility thresholds) |
| `services/shared/schemas/` | Contracts both sides use: `ctr_v1.py`, `ctr_v2.py`, versioned by file |
| `migrations/` | Alembic. `versions/` is one chain; a new table is a new file whose `down_revision` is the current head |
| `deploy/` | The droplet: `Caddyfile`, the systemd units, `backup.sh`, `restore-drill.sh`, `refresh-staging.sh`, `staging.env.example` (runbook: `docs/runbooks/deploy.md`) |
| `docs/` | `methodology.md`, `deferrals.md`, `process_standing_rules.md`, `references.md`, and the frozen documents (Thesis, Workbook, Research Spec, Phase 0 plan; they change only by a version bump, SR-011) |
| `docs/product/` | The Scope build spec (`scope_engineering_handoff_v1.md`), the shared definitions (`definitions_v1.md`), the trade-count reconciliation, the broker connector note |
| `docs/design/` | The design kit and screens; start at `docs/design/README.md` |
| `docs/adr/` | Architecture decisions, ADR-001 onward |
| `docs/runbooks/` | Deploy, data deletion, the data-flow map, charge rates, the crude series, adding a broker |
| `docs/phase0/` | Phase 0 method findings, corpus A, measured results |
| `docs/architecture/` | `tech-stack.md`: what the ADRs add up to |
| `docs/research/` | Research experiment records (`experiments/`) |
| `data/` | Synthetic data and records only. No trader data, ever (rule 1) |
| `data/fixtures/` | Synthetic or anonymised samples only |
| `data/golden/` | Golden outputs regenerated by `scripts/regenerate_golden.py`, never hand-edited |
| `data/market/` | Market data crossed from the fund (ADR 002): data files gitignored, `CROSSINGS.md` is the record |
| `data/null_rate/` | Records of the B2 null-rate and recall runs |
| `data/corpus/` | Built corpora - gitignored; they regenerate from code + seeds |
| `scripts/` | Runners and jobs outside the app; one row each in Scripts below |
| `tests/` | pytest; `tests/conftest.py` sets the environment and a per-test SQLite |
| `tests/unit/` | Unit tests by area; `tests/unit/repo/` holds the repo guards (no trader data, references, Makefile, this README) |
| `tests/integration/` | Upload to stored trips, through every layer |
| `tests/e2e/` | A trader's journey through the app: sign in, upload a tradebook, read the Mirror |
| `tests/reproducibility/` | Every transformation run twice; hashes must match; pinned digests |
| `tests/fixtures/` | Test fixtures: the Mirror contract, the frozen Mirror wording, the dial geometry |
| `tests/helpers/` | What test files share; a test file never imports another test file |
| `.github/` | The pull request template and the CI workflows |

## Scripts

Each runs from the repo root with `uv run python scripts/<name>`, unless its row says otherwise. The scripts run only by hand open with three lines: who runs it, when, and what it writes.

| Script | What it does | When it is run | Still in use |
|---|---|---|---|
| `benchmark_m1_core.py` | Measures effective samples per second for M1's conjugate core on each sampler backend (ADR-006); writes `docs/phase0/adr-006-benchmark.json` | By hand, when ADR-006's sampler choice is revisited | Yes, research; kept by founder ruling, 19 Nov 2026 |
| `build_corpus_a.py` | Builds corpus A (planted histories and nulls) into `data/corpus/`; `--quick` for a smoke run | When corpus A is rebuilt (`docs/phase0/corpus-a.md`) | Yes, research |
| `build_exchange_closures.py` | Writes the NSE and BSE closure days into `services/shared/market/exchange_closures.yaml` from the exchanges' daily bars; run with `uv run` and a token file. It carries over the file's hand-kept `announced` block: the NSE, BSE and MCX holidays ahead, from each exchange's circular (named there), which a challenge counts on. Each December, when the exchanges publish next year's lists, a person adds them with their circulars and moves each `through`; until then a challenge reaching past it says the calendar is not updated yet | Monthly, with the crude refresh; the `announced` block each December | Yes |
| `check_charge_rates.py` | Prices made-up orders with `rates.yaml` and with two brokers' published rates; exits 1 if they differ; never edits the table | As a job (`docs/runbooks/charge-rates.md`) | Yes |
| `compare_898_with_891.py` | Runs the independent prior-minute count and TICKET-891's on the repo's demo tradebook with seeded made-up 1-minute bars, and prints both figures, both denominators, how many trips the two classify differently and each side's reasons for what it could not measure; exits 0 only if they agree. Synthetic data only: it reads no real history (rule 1) | When either count changes; `tests/unit/independent/test_ticket_898_agreement.py` runs it | Yes |
| `extend_crude_series.py` | Brings the MCX crude 1-minute series current; run with `uv run` and a token file | Monthly (`docs/runbooks/crude-series.md`) | Yes |
| `first_real_run.py` | Runs the import on one real tradebook and prints counts only; writes nothing. The tradebook stays outside the repo and nothing it prints is committed: no real trader's history or figure goes in git (rule 1) | By hand, when an import needs checking on a real file | Yes, by hand; kept by founder ruling, 19 Nov 2026 |
| `hash_check.py` | The check behind `make hash-check`: says "not locked yet" and exits 0 while the research framework is a draft with no hash file; after the lock, exits 1 if the file changed, the hash is missing, or the hash was written early. Writes nothing | By `make hash-check`, and in CI once the framework is locked | Yes |
| `independent_count_898.py` | A second, independent count of the prior-minute figure and of +5, +15, +30 and +60 minutes after entry, written from Research Spec section 4.7 and the raw bars only (it does not import the TICKET-891 module); prints the counts, the trips it could not measure with their reason, and the denominators; `--per-trip` writes each trip's outcome, which stays outside git. What it prints for a real history is never committed (rule 1) | By hand, when TICKET-891's figure is checked against a real tradebook and 1-minute bars | Yes, by hand |
| `lock_charge_rates.py` | Pins new rows of `rates.yaml` in its lock file; refuses if a pinned row changed | After appending rows to `rates.yaml` | Yes |
| `make_angelone_fixture.py` | Writes the made-up Angel One trade history workbook (`python -m scripts.make_angelone_fixture`), the same bytes on every OS | When the Angel One fixture changes | Yes; the Angel One golden and reader tests use it |
| `make_dhan_global_fixture.py` | Writes the made-up Dhan Global Transactions CSV, one row per contract per day with Dhan's charges (`python -m scripts.make_dhan_global_fixture`) | When the Dhan Global Transactions fixture changes | Yes; the Dhan Global Transactions golden and reader tests use it |
| `make_fyers_fixture.py` | Writes the made-up Fyers trade book CSV for one financial year (`python -m scripts.make_fyers_fixture`); also builds last year's file and the header variant for tests | When the Fyers fixture changes | Yes; the Fyers golden and reader tests use it |
| `make_groww_fixture.py` | Writes the made-up Groww fixture workbook, the same bytes on every OS | When the Groww fixture changes | Yes; the Groww golden test uses it |
| `make_upstox_fixture.py` | Writes the made-up Upstox trade report workbook (`python -m scripts.make_upstox_fixture`), the same bytes on every OS | When the Upstox fixture changes | Yes; the Upstox golden and reader tests use it |
| `make_zerodha_fixture.py` | Writes the made-up Zerodha Console tradebook fixture, as CSV and as XLSX, the same bytes on every OS | When the Zerodha fixture changes | Yes; the Zerodha golden test uses it |
| `pr_preflight.py` | Before a PR: merges `origin/main` into the branch in a throwaway worktree and stops on a conflict, runs `tests/unit/repo` (`--suite` for all), lists RED assertions changed after the RED commit, and counts the tests that read a rendered page; writes nothing | By hand, before every PR and after each merge of main (TICKET-1043) | Yes |
| `prepush.py` | The quick check before `git push`: commit authors are on the team list, `origin/main` is merged in, `ruff format --check .` and `ruff check .` pass, added files are LF, and the branch adds no 4+ digit number or `TICKET-` key under `services/`. Prints one line per failure and exits 1, or `prepush: OK`; fetches `origin` but writes nothing else and fixes nothing | By the developer, by hand, before every `git push` (`CONTRIBUTING.md`) | Yes |
| `prepush_authors.txt` | The list `prepush.py` reads: team author emails only, one per line, each one already a commit author on main (`#` lines are comments); not run | Read by `prepush.py` on every run; edited when the team changes | Yes |
| `real_shape_check.py` | Checks, in aggregates only, whether a trader's data has the shape M1 assumes; prints only, writes nothing, and what it prints is never committed (rule 1) | By hand, when M1's shape assumption is in question; TICKET-897 Stage A cites it | Yes, research; kept by founder ruling, 19 Nov 2026 |
| `regenerate_golden.py` | Shows the golden diff and, with `--yes`, rewrites `data/golden/` (`--groww` for Groww's) | Only when a behaviour change is intended | Yes |
| `run_null_rate_b2.py` | How often B2 fires on corpus A's nulls, with nothing planted (Research Spec section 6.2); writes `docs/phase0/null-rate-b2.json` (`recall-b2.json` with `--planted`), rows to `data/null_rate/` | TICKET-897 Stage A, step 5 | Yes, research |
| `run_sbc_m1.py` | Simulation-based calibration of M1, 1,000 replications (Research Spec section 6.4); writes `docs/phase0/sbc-m1.json` | TICKET-897 Stage A, step 6 | Yes, research |
| `split_series_by_day.py` | Splits a single-file 1-minute series into one gzip file per day and its manifest under `data/market/<UNDERLYING>/`, proving every row landed byte for byte before the manifest is written | Once per underlying, when its series moves to the day files (`docs/runbooks/crude-series.md`) | Yes |
| `xlsx_fixture.py` | The small workbook writer the made-up broker fixtures share: one sheet, deterministic bytes; not run on its own | Imported by the Upstox and Angel One fixture scripts | Yes |

## Rules
1. **No trader data in this repo. Ever** — and that includes anything *derived* from
   one trader's history: a count, a rate, a distribution, a holding-time median. Git
   history cannot be deleted on request, so a trader fact committed here breaks the
   deletion promise made to recruits. Findings split three ways:
   - **about the method** (instrument-agnostic, no trader in it) → `docs/phase0/method-findings.md`
   - **about one trader** → outside the repo, beside the tradebooks, under the deletion runbook
   - **across partners** (a distribution, not a profile) → the repo, at week 8
   This applies to commit messages too. `.gitignore` blocks csv/xlsx outside `fixtures/`.
2. **No fund code or fund data in this repo.** The fund/product wall (Thesis §19) is enforced by keeping them apart.
3. **Pre-registrations live here, in git** (Research Spec §14). A change to `prereg/` after the kickoff hash is a major version with a decision-log row.
4. Runner ≠ ruler: whoever runs a charged analysis does not rule on it.

## Where the docs live

- [docs/README.md](docs/README.md) - the index of every document (written under the repo audit, Order 6; until it lands, start from the lines below).
- `docs/product/scope_engineering_handoff_v1.md` - the Scope build spec. If anything elsewhere disagrees, it wins.
- `docs/product/definitions_v1.md` - trading day, same-day vs held, B2, net vs gross, win and loss.
- `docs/methodology.md`, `docs/deferrals.md`, `docs/process_standing_rules.md`, `docs/adr/`.
- How a change reaches `main` (branches, commits, review, merge): [CONTRIBUTING.md](CONTRIBUTING.md). Where the documents the code cites live: [docs/references.md](docs/references.md).
