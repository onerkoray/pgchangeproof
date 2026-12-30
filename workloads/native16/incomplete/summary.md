# PostgreSQL change report

**Inconclusive** · PostgreSQL 16.16 · trueup 0.8.2 · migration 122978 µs

| Check | Result | Observation |
|---|---|---|
| migration | Pass | Committed |
| execution | Pass | 1 of 1 committed, committed |
| contract_coverage | Inconclusive | 11 required assertions |
| contract.count | Pass | before true, after true, restored true |
| contract.total | Pass | before true, after true, restored true |
| contract.currency | Pass | before true, after true, restored true |
| contract.epoch | Pass | before true, after true, restored true |
| contract.orphan_count | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| contract.invalid_rows | Inconclusive | before true, after unknown, restored true |
| contract.invalid_wrong | Inconclusive | before true, after unknown, restored true |
| contract.invalid_missing | Inconclusive | before true, after unknown, restored true |
| contract.invalid_absent | Inconclusive | before true, after unknown, restored true |
| contract.invalid_float | Inconclusive | before true, after unknown, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| workload.primary.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 341 us |
| workload.primary.during | Pass | 293 ok, 0 errors (0 canceled), 0 unissued, p95 305 us |
| workload.primary.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 55 us |
| regression.primary | Pass | p95 change -8387 bps, limit 100000 bps |
| workload.orders.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 339 us |
| workload.orders.during | Pass | 293 ok, 0 errors (0 canceled), 0 unissued, p95 492 us |
| workload.orders.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 136 us |
| regression.orders | Pass | p95 change -5988 bps, limit 100000 bps |
| reader_wait | Pass | 10 polls, 0 blocked, max observed 0 us, max gap 22950 us, limit 100 ms |

Required post p95 ≤ 200000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 122168 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
