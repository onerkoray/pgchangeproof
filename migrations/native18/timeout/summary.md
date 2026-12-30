# PostgreSQL change report

**Fail** · PostgreSQL 18.7 · trueup 0.8.2 · migration 805461 µs

| Check | Result | Observation |
|---|---|---|
| migration | Fail | SQLSTATE 57014 |
| execution | Fail | 0 of 3 committed, rolled_back, Statement at step 2 |
| contract_coverage | Inconclusive | 4 required assertions |
| contract.conserved | Inconclusive | before true, after unknown, restored true |
| contract.linked | Inconclusive | before true, after unknown, restored true |
| contract.memo_required | Inconclusive | before true, after unknown, restored true |
| contract.unchanged | Inconclusive | before true, after unknown, restored true |
| protected_rows | Inconclusive | Unavailable |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 1143 us |
| during | Pass | 286 successful, 0 errors, p95 2108 us |
| post | Inconclusive | 0 successful, 0 errors, p95 unavailable |
| reader_wait | Pass | 79 polls, 0 blocked, max observed 0 us, max gap 14281 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · rolled_back

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | RolledBack | 3136 |
| 2 | Transaction | Failed | 801903 |
| 3 | Transaction | Skipped | — |

Statement error at step 2 · SQLSTATE 57014. 0 step(s) committed.

### Candidate after failure · independent connection

- conserved · true
- linked · true
- memo_required · true
- unchanged · true
- Protected rows compared with baseline · Pass


Only declared probes, contracts and the protected table are covered. Fixture restoration does not test inverse migration.
