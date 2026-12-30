# PostgreSQL change report

**Fail** · PostgreSQL 17.12 · trueup 0.8.2 · migration 1221833 µs

| Check | Result | Observation |
|---|---|---|
| Docker limits | Verified | 2000 mCPU, 1024 MiB RAM, 96 processes, 512 MiB tmpfs |
| Runtime | Verified | Network none, read-only root true, cleanup confirmed true |
| migration | Pass | Committed |
| contract_coverage | Pass | 3 required assertions |
| contract.conserved | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| contract.memo_required | Fail | before true, after false, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 2403 us |
| during | Pass | 220 successful, 0 errors, p95 6111 us |
| post | Pass | 200 successful, 0 errors, p95 2195 us |
| reader_wait | Pass | 78 polls, 0 blocked, max observed 0 us, max gap 59749 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
