# PostgreSQL change report

**Inconclusive** · PostgreSQL 16.16 · trueup 0.8.2 · migration 1170 µs

| Check | Result | Observation |
|---|---|---|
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
| workload.primary.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 220 us |
| workload.primary.during | Pass | 17 ok, 0 errors (0 canceled), 0 unissued, p95 unknown us |
| workload.primary.post | Inconclusive | 34 ok, 0 errors (0 canceled), 86 unissued, p95 unknown us |
| regression.primary | Inconclusive | p95 change unknown, limit 100000 bps |
| workload.orders.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 270 us |
| workload.orders.during | Pass | 19 ok, 0 errors (0 canceled), 0 unissued, p95 unknown us |
| workload.orders.post | Inconclusive | 36 ok, 0 errors (0 canceled), 84 unissued, p95 unknown us |
| regression.orders | Inconclusive | p95 change unknown, limit 100000 bps |
| reader_wait | Pass | 4 polls, 0 blocked, max observed 0 us, max gap 21541 us, limit 100 ms |

Required post p95 ≤ 200000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 795 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
