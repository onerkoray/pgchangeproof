# PostgreSQL change report

**Pass** · PostgreSQL 18.7 · trueup 0.8.2 · migration 139397 µs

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
| baseline | Pass | 200 successful, 0 errors, p95 93 us |
| during | Pass | 57 successful, 0 errors, p95 unavailable |
| post | Pass | 200 successful, 0 errors, p95 85 us |
| reader_wait | Pass | 14 polls, 0 blocked, max observed 0 us, max gap 12751 us, limit 100 ms |

Required post p95 ≤ 100000 µs with at least 100 successes. Reader wait ≤ 100 ms.


## Migration · committed

| Step | Mode | State | Time (µs) |
|---|---|---|---:|
| 1 | Autocommit | Committed | 11033 |
| 2 | Transaction | Committed | 126778 |
| 3 | Transaction | Committed | 1029 |


Only declared probes, contracts and the protected table are covered. Fixture restoration does not test inverse migration.
