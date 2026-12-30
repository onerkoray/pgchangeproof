# PostgreSQL change report

**Fail** · PostgreSQL 16.16 · trueup 0.8.2 · migration 92909 µs

| Check | Result | Observation |
|---|---|---|
| Docker limits | Verified | 2000 mCPU, 1024 MiB RAM, 96 processes, 512 MiB tmpfs |
| Runtime | Verified | Network none, read-only root true, cleanup confirmed true |
| migration | Pass | Committed |
| execution | Pass | 2 of 2 committed, committed |
| contract_coverage | Pass | 6 required assertions |
| contract.count | Pass | before true, after true, restored true |
| contract.total | Pass | before true, after true, restored true |
| contract.currency | Pass | before true, after true, restored true |
| contract.epoch | Pass | before true, after true, restored true |
| contract.orphan_count | Fail | before true, after false, restored true |
| contract.linked | Fail | before true, after false, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| workload.primary.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 8363 us |
| workload.primary.during | Pass | 41 ok, 0 errors (0 canceled), 0 unissued, p95 unknown us |
| workload.primary.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 7499 us |
| regression.primary | Pass | p95 change -1033 bps, limit 100000 bps |
| workload.orders.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 9717 us |
| workload.orders.during | Pass | 41 ok, 0 errors (0 canceled), 0 unissued, p95 unknown us |
| workload.orders.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 8322 us |
| regression.orders | Pass | p95 change -1435 bps, limit 100000 bps |
| reader_wait | Inconclusive | 5 polls, 2 blocked, max observed 34789 us, max gap 96896 us, limit 100 ms |

Required post p95 ≤ 200000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 44121 |
| 2 | Transaction | Committed | 15276 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
