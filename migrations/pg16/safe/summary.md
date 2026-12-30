# PostgreSQL change report

**Pass** · PostgreSQL 16.16 · trueup 0.8.2 · migration 1356034 µs

| Check | Result | Observation |
|---|---|---|
| Docker limits | Verified | 2000 mCPU, 1024 MiB RAM, 96 processes, 512 MiB tmpfs |
| Runtime | Verified | Network none, read-only root true, cleanup confirmed true |
| migration | Pass | Committed |
| execution | Pass | 2 of 2 committed, committed |
| contract_coverage | Pass | 3 required assertions |
| contract.conserved | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| contract.memo_required | Pass | before true, after true, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 2777 us |
| during | Pass | 233 successful, 0 errors, p95 6798 us |
| post | Pass | 200 successful, 0 errors, p95 2353 us |
| reader_wait | Pass | 88 polls, 0 blocked, max observed 0 us, max gap 30320 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 1316710 |
| 2 | Transaction | Committed | 18841 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
