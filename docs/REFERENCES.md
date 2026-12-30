# Examples reviewed for the first spike

Reviewed on 23 December 2026. The competing products were studied through published examples and documentation. Only trueup and PostgreSQL were exercised against the new lab.

| Reference | Observation | Decision for this prototype |
|---|---|---|
| [Rehearsal DB tutorial](https://ddupasquier.github.io/rehearsal-db/tutorial/) and [fixture at 9071c08](https://github.com/Ddupasquier/rehearsal-db/tree/9071c08db0b48d1a98bcf1d96ee6620a1b0cc38d/tests/fixtures/postgresql-project) | The configuration, demo contract and proof distinguish rows that already exist from an empty database. A constraint can require a prior backfill. | Use an original synthetic ledger. Include both an invalid migration and a successful backfill with an omitted constraint. Explicit SQL postconditions detect the latter. |
| [Atlas workload example](https://atlasgo.io/changelog/testing-workloads) | A transaction rate, concurrent traffic, error bounds, stalls and lock budgets are specified together. | Record client observations and PostgreSQL wait evidence separately. This lab has one closed-loop reader. A rate-controlled multi-client workload is still future work. |
| [pgreplay](https://github.com/laurenz/pgreplay) | Recorded activity has timing and session semantics. | A deterministic parameter sequence avoids processing real logs. This experiment cannot establish production load fidelity. |
| [PostgreSQL locking](https://www.postgresql.org/docs/17/view-pg-locks.html) and [blocker identification](https://www.postgresql.org/docs/17/functions-info.html) | A wait can start between samples. The timestamp may briefly be missing. | Store maximum sampled wait, sample count, maximum gap and unknown state. A missing timestamp on an observed block prevents a clean pass. |

The practical question for a pilot is whether a reviewer finds the portable change record and policy replay useful alongside existing tools. No head-to-head benchmark or claim of feature superiority is supported by these runs.
