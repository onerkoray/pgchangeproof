# Execution contract · M2

This increment implements the migration execution work from design issue 07. Use it to answer two different questions. Did the requested SQL succeed? What persisted in the candidate database when execution stopped? A correct negative test still returns exit 1 and blocks deployment.

## Plans

Existing pgchangeproof.plan/0 plans run in one transaction. Version 1 adds a required execution object. Supply an entry in modes for each migration file. Compare [rollback](../examples/ledger/rollback.json) and [partial](../examples/ledger/partial.json). Both execute the same SQL in the same order. Only the transaction boundaries differ. The following excerpt shows the latter.

```json
{
  "schema": "pgchangeproof.plan/1",
  "migration": ["increment.sql","marker.sql","require.sql","backfill.sql"],
  "execution": {
    "modes": ["autocommit","transaction","transaction","autocommit"],
    "statement_timeout_ms": 8000,
    "lock_timeout_ms": 3000
  }
}
```

- A plan contains 1 to 16 ordered files. Each holds one PostgreSQL statement. Each adjacent run of transaction entries is a single atomic group. A standalone autocommit step ends any preceding group and executes outside an explicit transaction. Place CREATE INDEX CONCURRENTLY in such a step.
- The old schema rejects a supplied execution object. The new schema rejects missing or unknown modes, mismatched lengths and unexpected fields. Statement timeouts range from 50 to 60000 ms. Lock timeouts must be positive and strictly shorter. The session also has a 15 second idle-in-transaction timeout. The Docker deadline covers the worker independently.
- The guard rejects client metacommands at the start of a line, leading comments, explicit transaction control and unlisted leading verbs. PostgreSQL parses each statement using the extended protocol. There is no semicolon splitting, psql interpreter or arbitrary batch mode. A malformed statement can pass structural validation and fail at execution. The guard is conservative and incomplete. Review all SQL before running it.

## State transitions

| Event | Current group | Earlier committed steps | Following files |
|---|---|---|---|
| All statements and COMMIT succeed | committed | retained | continue |
| Statement error in transaction | successful members rolled_back after ROLLBACK, erroneous member failed | retained | skipped |
| Constraint violation at COMMIT | all members rolled_back, error attached to group end | retained | skipped |
| Autocommit error | current member failed, catalog effects possible | retained | skipped |
| Connection loss without a server code or unconfirmed explicit rollback | operational failure, no successful evidence published | no compensating writes | stop |

The runner never retries SQL. Discard the candidate after inspection. A rollback applies to the current SQL transaction. Sequence increments, external effects, previously committed steps and artifacts of concurrent index builds may persist. The tool never issues an automatic inverse migration against a live system.

## Evidence and interpretation

Observations version 1 adds a required journal containing execution settings, one-based step ordinals, client-observed microseconds and final states. A skipped file has a null elapsed time. A step's time excludes the enclosing explicit COMMIT. Total migration time includes session settings, group creation and finalization. A commit-phase error is attached to the last ordinal of its group. This does not identify the statement that introduced a deferred violation.

After a database error, the writer is closed. A new read-only connection evaluates the original baseline predicates on the same candidate. journal.recheck.assertions follows the contract array in order. A separate trueup run compares the protected table against the base and records changed, added and missing rows. A null assertion or unavailable comparison means unknown. An unavailable comparison cannot turn failure into success. Successful runs evaluate after_file predicates in the standard contracts field. A later fresh restore of the original dump serves a separate purpose and cannot establish rollback.

| Example | SQLSTATE | Expected evidence on both majors |
|---|---|---|
| safe | — | Two committed statements and matching rows |
| concurrent | — | Valid, ready index and two committed transactional changes |
| rollback | 23502 | Account update and added column rolled back. Step 3 failed. Step 4 skipped. |
| partial | 23502 | Account update committed. Added column rolled back. One row differs. |
| autocommit_error | 23502 | First update committed. Statement 2 failed. Final DDL skipped. |
| deferred | 23505 | Both statements ran. COMMIT rejected duplicate balances. Original constraint state and balances restored. |
| timeout | 57014 | An intentional three-second sleep exceeded 800 ms. The earlier write rolled back. This code can also indicate other query cancellations. |
| syntax_error | 42601 | Incomplete DDL rejected. Earlier write rolled back. |
| index_error | 23505 | Duplicate keys prevented a unique concurrent build. An invalid index remained visible even with zero changed account rows. |

The host validates the worker version, plan digest and requested execution settings. Offline verification derives legal step states from group boundaries, failure phase and ordinal, then regenerates report and summary bytes. Existing M0 and M1 evidence remains readable. Integrity checks rely on a separately trusted manifest digest for provenance. Included pins are reproducibility aids.

## Residual scope

The report shows a single closed-loop reader and a sampled blocker. Separate fixed-rate load generation, multi-client coordination, external trusted fixture import and production down-migration testing remain outside this increment. A passing example measures this fixture and its declared predicates only.
