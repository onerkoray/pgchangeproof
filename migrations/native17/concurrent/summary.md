# PostgreSQL change report

**Pass** · PostgreSQL 17.12 · trueup 0.8.2 · migration 180336 µs

| Check | Result | Observation |
|---|---|---|
| migration | Pass | Committed |
| execution | Pass | 3 of 3 committed, committed |
| contract_coverage | Pass | 4 required assertions |
| contract.conserved | Pass | before true, after true, restored true |
| contract.linked | Pass | before true, after true, restored true |
| contract.memo_required | Pass | before true, after true, restored true |
| contract.no_index | Pass | before true, after true, restored true |
| protected_rows | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| fresh_restore | Pass | 1000 to 1000 rows, 0 changed, 0 missing, 0 added, column coverage true |
| baseline | Pass | 200 successful, 0 errors, p95 363 us |
| during | Pass | 55 successful, 0 errors, p95 unavailable |
| post | Pass | 200 successful, 0 errors, p95 420 us |
| reader_wait | Pass | 19 polls, 0 blocked, max observed 0 us, max gap 10718 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Autocommit | Committed | 16418 |
| 2 | Transaction | Committed | 158328 |
| 3 | Transaction | Committed | 2025 |

Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.
