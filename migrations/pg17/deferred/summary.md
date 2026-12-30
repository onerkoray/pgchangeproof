# PostgreSQL change report

**Fail** · PostgreSQL 17.12 · trueup 0.8.2 · migration 102738 µs

| Check | Result | Observation |
|---|---|---|
| Docker limits | Verified | 2000 mCPU, 1024 MiB RAM, 96 processes, 512 MiB tmpfs |
| Runtime | Verified | Network none, read-only root true, cleanup confirmed true |
| migration | Fail | SQLSTATE 23505 |
| execution | Fail | 0 of 2 committed, rolled_back, Commit at step 2 |
| contract_coverage | Inconclusive | 5 required assertions |
| contract.conserved | Inconclusive | before true, after unknown, restored true |
| contract.linked | Inconclusive | before true, after unknown, restored true |
| contract.memo_required | Inconclusive | before true, after unknown, restored true |
| contract.no_unique | Inconclusive | before true, after unknown, restored true |
| contract.unchanged | Inconclusive | before true, after unknown, restored true |
| protected_rows | Inconclusive | Unavailable |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 4493 us |
| during | Pass | 15 successful, 0 errors, p95 unavailable |
| post | Inconclusive | 0 successful, 0 errors, p95 unavailable |
| reader_wait | Pass | 7 polls, 4 blocked, max observed 74064 us, max gap 46919 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · rolled_back

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | RolledBack | 50591 |
| 2 | Transaction | RolledBack | 25149 |

Commit error at step 2 · SQLSTATE 23505. 0 step(s) committed.

### Candidate after failure · independent connection

- conserved · true
- linked · true
- memo_required · true
- no_unique · true
- unchanged · true
- Protected rows compared with baseline · Pass

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
