# PostgreSQL change report

**Fail** · PostgreSQL 17.12 · trueup 0.8.2 · migration 803149 µs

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
| baseline | Pass | 200 successful, 0 errors, p95 65 us |
| during | Pass | 295 successful, 0 errors, p95 2563 us |
| post | Inconclusive | 0 successful, 0 errors, p95 unavailable |
| reader_wait | Pass | 73 polls, 0 blocked, max observed 0 us, max gap 14638 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · rolled_back

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | RolledBack | 1068 |
| 2 | Transaction | Failed | 801592 |
| 3 | Transaction | Skipped | — |

Statement error at step 2 · SQLSTATE 57014. 0 step(s) committed.

### Candidate after failure · independent connection

- conserved · true
- linked · true
- memo_required · true
- unchanged · true
- Protected rows compared with baseline · Pass

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
