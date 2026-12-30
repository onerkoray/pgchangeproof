# PostgreSQL change report

**Fail** · PostgreSQL 18.7 · trueup 0.8.2 · migration 11583 µs

| Check | Result | Observation |
|---|---|---|
| migration | Fail | SQLSTATE 23505 |
| execution | Fail | 0 of 2 committed, failed_autocommit, Statement at step 1 |
| contract_coverage | Inconclusive | 5 required assertions |
| contract.conserved | Inconclusive | before true, after unknown, restored true |
| contract.linked | Inconclusive | before true, after unknown, restored true |
| contract.memo_required | Inconclusive | before true, after unknown, restored true |
| contract.no_index | Inconclusive | before true, after unknown, restored true |
| contract.no_invalid | Inconclusive | before true, after unknown, restored true |
| protected_rows | Inconclusive | Unavailable |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 3845 us |
| during | Pass | 5 successful, 0 errors, p95 unavailable |
| post | Inconclusive | 0 successful, 0 errors, p95 unavailable |
| reader_wait | Pass | 2 polls, 0 blocked, max observed 0 us, max gap 17549 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · failed_autocommit

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Autocommit | Failed | 9406 |
| 2 | Transaction | Skipped | — |

Statement error at step 1 · SQLSTATE 23505. 0 step(s) committed.

### Candidate after failure · independent connection

- conserved · true
- linked · true
- memo_required · true
- no_index · false
- no_invalid · false
- Protected rows compared with baseline · Pass


Only declared probes, contracts and the protected table are covered. Fixture restoration does not test inverse migration.
