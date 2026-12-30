# PostgreSQL change report

**Fail** · PostgreSQL 17.12 · trueup 0.8.2 · migration 63108 µs

| Check | Result | Observation |
|---|---|---|
| Docker limits | Verified | 2000 mCPU, 1024 MiB RAM, 96 processes, 512 MiB tmpfs |
| Runtime | Verified | Network none, read-only root true, cleanup confirmed true |
| migration | Pass | Committed |
| execution | Pass | 1 of 1 committed, committed |
| contract_coverage | Pass | 6 required assertions |
| contract.count | Pass | before true, after true, restored true |
| contract.total | Pass | before true, after true, restored true |
| contract.currency | Pass | before true, after true, restored true |
| contract.epoch | Pass | before true, after true, restored true |
| contract.orphan_count | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| workload.primary.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 6491 us |
| workload.primary.during | Pass | 68 ok, 0 errors (0 canceled), 0 unissued, p95 unknown us |
| workload.primary.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 14111 us |
| regression.primary | Fail | p95 change +11739 bps, limit 5000 bps |
| workload.orders.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 8070 us |
| workload.orders.during | Pass | 69 ok, 0 errors (0 canceled), 0 unissued, p95 unknown us |
| workload.orders.post | Fail | 120 ok, 0 errors (0 canceled), 0 unissued, p95 53071 us |
| regression.orders | Fail | p95 change +55763 bps, limit 5000 bps |
| reader_wait | Pass | 4 polls, 0 blocked, max observed 0 us, max gap 61976 us, limit 100 ms |

Required post p95 ≤ 20000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 40445 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
