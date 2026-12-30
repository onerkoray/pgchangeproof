# PostgreSQL change report

**Inconclusive** · PostgreSQL 17.12 · trueup 0.8.2 · migration 122154 µs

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
| workload.primary.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 215 us |
| workload.primary.during | Pass | 272 ok, 0 errors (0 canceled), 0 unissued, p95 734 us |
| workload.primary.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 132 us |
| regression.primary | Pass | p95 change -3860 bps, limit 100000 bps |
| workload.orders.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 207 us |
| workload.orders.during | Pass | 271 ok, 0 errors (0 canceled), 0 unissued, p95 684 us |
| workload.orders.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 225 us |
| regression.orders | Pass | p95 change +869 bps, limit 100000 bps |
| reader_wait | Pass | 10 polls, 0 blocked, max observed 0 us, max gap 22416 us, limit 100 ms |

Required post p95 ≤ 200000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 121543 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
