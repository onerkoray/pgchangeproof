# PostgreSQL change report

**Fail** · PostgreSQL 17.12 · trueup 0.8.2 · migration 498254 µs

| Check | Result | Observation |
|---|---|---|
| Docker limits | Verified | 2000 mCPU, 1024 MiB RAM, 96 processes, 512 MiB tmpfs |
| Runtime | Verified | Network none, read-only root true, cleanup confirmed true |
| migration | Pass | Committed |
| contract_coverage | Pass | 2 required assertions |
| contract.conserved | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 1926 us |
| during | Pass | 10 successful, 0 errors, p95 unavailable |
| post | Pass | 200 successful, 0 errors, p95 1866 us |
| reader_wait | Fail | 39 polls, 36 blocked, max observed 452432 us, max gap 36261 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
