# PostgreSQL change report

**Fail** · PostgreSQL 16.16 · trueup 0.8.2 · migration 655989 µs

| Check | Result | Observation |
|---|---|---|
| migration | Pass | Committed |
| execution | Pass | 2 of 2 committed, committed |
| contract_coverage | Pass | 6 required assertions |
| contract.count | Pass | before true, after true, restored true |
| contract.total | Pass | before true, after true, restored true |
| contract.currency | Pass | before true, after true, restored true |
| contract.epoch | Pass | before true, after true, restored true |
| contract.orphan_count | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| workload.primary.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 194 us |
| workload.primary.during | Fail | 91 ok, 16 errors (16 canceled), 0 unissued, p95 unknown us |
| workload.primary.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 222 us |
| regression.primary | Pass | p95 change +1443 bps, limit 100000 bps |
| workload.orders.baseline | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 245 us |
| workload.orders.during | Pass | 107 ok, 0 errors (0 canceled), 0 unissued, p95 546 us |
| workload.orders.post | Pass | 120 ok, 0 errors (0 canceled), 0 unissued, p95 233 us |
| regression.orders | Pass | p95 change -489 bps, limit 100000 bps |
| reader_wait | Fail | 36 polls, 32 blocked, max observed 149236 us, max gap 20835 us, limit 100 ms |

Required post p95 ≤ 200000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Transaction | Committed | 3132 |
| 2 | Transaction | Committed | 652147 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
