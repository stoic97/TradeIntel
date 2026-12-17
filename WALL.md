# The Wall

*Drafted from ADR-002 and methodology §3. In force from the sign-off at the end of this file.*

## The boundary

This repository contains **product code only**.

Fund code (strategies, order logic, fund research, investor reporting) lives in a separate repository, in a separate GitHub organization, in a separate cloud account. TradeIntel (Scope) reads retail traders' histories on the same market the fund trades. Trader data never enters the fund, and the fund never produces behavioural priors from it (thesis §19, Research Specification §12.2).

## What crosses the boundary

Two flows. Both one-directional. Both logged.

| Flow | Direction | Contents | Logged where |
|---|---|---|---|
| Market data | Fund → Product (read-only) | Licensed tick history, regime labels, release calendars | Every read is logged in the shared bucket's access log |
| Aggregate priors | Fund → Product | A versioned config file: `{move_id, as_offered_prior, as_followed_prior, n_iterations, provenance_note}` | Logged in the DOF ledger |

Nothing crosses from the product to the fund.

## What does not cross

- Trader data: it never enters the fund environment, ever.
- Fund strategy rules, parameters, or notebooks.
- Fund positions, P&L, or investor data.
- Product secrets or infrastructure credentials.

No fund code, data or credentials in this repository; no trader data in the fund's.

## Accounts and secrets

The product and the fund keep separate accounts and separate secret stores (methodology §3 and §14). A repository with separate access is a wall; a directory in a shared repository is not (ADR-002, alternatives considered).

## Changing this file

This file is updated only by a pull request approved by both the CEO and the engineering lead. Every architecture decision record that touches data flow refers to it.

## Deviation, minuted

A partner export was imported on 7 Oct 2026 before this file was signed. Recorded 17 Dec 2026.

## Timing of the signature

ADR-002 tied the CEO's sign-off to "when the accounts are split" (stage 1). The founder's ruling on TICKET-937, 17 Dec 2026, overtakes that: this file is signed now, and the account split at stage 1 does not wait on, or re-open, the signature.

Signed off: rikk, founder (holding the CEO's role from Pawan since 11 Dec 2026), 17 Dec 2026, TICKET-937
