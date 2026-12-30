# PgChangeProof 1.9.0 validation

Three PostgreSQL servers ran concurrently for 30 minutes each on one Linux virtual disk. All 804,260 acknowledged updates reconciled before interruption and after each of six immediate shutdowns. Each server preserved its committed markers, discarded both uncommitted changes and completed a clean final stop.

The most important timing result is the gap between typical and exceptional updates. The three aggregate p95 values stayed between 4.032 and 4.086 ms. Individual updates reached 217 to 445 ms. Test tighter latency budgets on dedicated hardware before sizing a production pool.

## Sustained writes

Each cluster held 100,000 checksummed rows. Four independent sessions updated disjoint partitions with a 25 ms pause between writes. All 180 measurement windows contained updates from every client. Durations exclude initialization and the two recovery cycles. Percentiles pool the per-update samples for each server.

| PostgreSQL | Load (s) | Updates | Updates/s | p50 ms | p95 ms | p99 ms | Max ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 1800.062 | 268,174 | 148.98 | 0.888 | 4.032 | 9.817 | 445.255 |
| 17.12 | 1800.024 | 268,111 | 148.95 | 0.895 | 4.050 | 9.860 | 319.483 |
| 18.7 | 1800.034 | 267,975 | 148.87 | 0.912 | 4.086 | 9.860 | 217.129 |

## Early and late windows

The endpoints compare the median 30-second p95 in the first and last five minutes. The fixture ran alongside build, smoke and Docker qualification jobs early in the test. All versions shared CPU, cache and disk. Treat these deltas as descriptive timing changes. They cannot establish performance regressions or server rankings.

| PostgreSQL | First p95 ms | Last p95 ms | Change | Lowest window updates/s | Highest window updates/s |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 5.401 | 2.630 | -51.31% | 129.68 | 152.77 |
| 17.12 | 4.988 | 2.712 | -45.63% | 130.57 | 152.77 |
| 18.7 | 5.095 | 2.754 | -45.95% | 131.24 | 152.83 |

## WAL generation and disk occupancy

The workload counters are deltas from after fixture setup through the final forced checkpoint. The independent, read-only space observer sampled 101 times per server across 25 minutes starting about two minutes into the workload. Logical size includes segment files retained for reuse. Allocated space uses filesystem block counts. Neither measure is the volume of WAL generated.

| PostgreSQL | Generated MiB | WAL records | Full-page images | Syncs | Total sync ms | Logical range MiB | Peak allocated MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 588.40 | 913,156 | 90,904 | 262,717 | 229427.96 | 48 to 48 | 48.00 |
| 17.12 | 580.12 | 897,785 | 89,562 | 261,181 | 227507.24 | 48 to 48 | 48.00 |
| 18.7 | 566.31 | 892,148 | 87,210 | 261,479 | 228178.93 | 48 to 48 | 48.00 |

All 303 observations showed 48 MiB in three 16 MiB files even though each server generated over 560 MiB of WAL. The logs recorded checkpoint recycling. A server with retention slots or a delayed archive may need substantially more capacity.

## Checkpoints and autovacuum

The timed and requested columns use PostgreSQL's native counters. PostgreSQL 18 provides a separate completed count. The checkpoint write duration includes pacing and should not be treated as transaction stall time. The forced column measures one explicit end-of-run checkpoint. Each ledger used a 1% vacuum scale factor and a threshold of 50.

| PostgreSQL | Timed | Requested | Completed | Buffers | Write s | Sync ms | Forced ms | Auto vacuums | Peak dead estimate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 30 | 1 | 31 | 28,649 | 864.76 | 350.00 | 32.322 | 72 | 1,133 |
| 17.12 | 30 | 1 | 31 | 18,134 | 861.66 | 327.00 | 30.831 | 73 | 1,062 |
| 18.7 | 30 | 1 | 31 | 18,342 | 860.00 | 269.00 | 40.051 | 70 | 1,124 |

## Storage probes

Before each server started, the CLI synchronously wrote 16 MiB of random bytes and verified the entire direct read. The read includes starting dd and transferring bytes to the verifier. A second probe performed 128 sequential 8 KiB write and sync pairs. The final two columns come from database activity during the experiment and can include cached reads.

| PostgreSQL lab | Write + sync MiB/s | Direct read MiB/s | Sync p50 ms | Sync p95 ms | Sync p99 ms | Database blocks read | Block read ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 1685.45 | 147.06 | 1.594 | 3.000 | 4.117 | 283,703 | 2038.56 |
| 17.12 | 922.19 | 104.26 | 2.347 | 3.621 | 4.606 | 303,950 | 2310.08 |
| 18.7 | 640.20 | 77.68 | 2.366 | 4.087 | 6.090 | 298,139 | 17912.67 |

## Recovery

Both cycles began after the sustained workload. A fresh checkpoint preceded the committed marker. A separate transaction left a negative marker and 1,000 counter increments uncommitted. After a WAL switch, the runner requested immediate shutdown, observed redo start and completion and verified the full counter map. Readiness time includes establishing the new connection and checking settings. It excludes shutdown and row reconciliation.

| PostgreSQL | Cycle | Stop ms | Restart to ready ms | Committed markers | Pending change visible | Matched rows |
| --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 1 | 28.634 | 206.157 | 1 | No | 100,000 |
| 16.16 | 2 | 17.031 | 379.458 | 1, 2 | No | 100,000 |
| 17.12 | 1 | 31.232 | 490.537 | 1 | No | 100,000 |
| 17.12 | 2 | 23.983 | 321.556 | 1, 2 | No | 100,000 |
| 18.7 | 1 | 48.836 | 410.568 | 1 | No | 100,000 |
| 18.7 | 2 | 25.405 | 242.884 | 1, 2 | No | 100,000 |

## Release checks

All 36 preflight checks passed. These include 65 Rust tests, 88 compatibility checks and 20 endurance controls. Six additional live failure probes exercised wrong-major rejection and interruption on the three servers. Each preserved an unrelated file and removed its own cluster.

Six separate Docker migration rehearsals passed their expected outcomes. Backfill first committed two statements and scored 25. Constraint first rolled back with SQLSTATE 23502 and scored 75. The PostgreSQL 16 guest initially timed out during container runtime startup. A fresh standalone guest completed both cases. The three native endurance runs were uninterrupted. The local Actions harness exercised ten migration events and two release cases with recorded evidence. No hosted workflow was dispatched.

Use the [protocol](ENDURANCE.md) to verify the signed recordings. The bound set digest is recorded in docs/endurance-190.json. The raw latencies and counters remain in endurance-recordings, WAL space observations in wal-recordings and independent short traces in endurance-smoke. The files use a lab signing identity. The source and distribution inventories use a separate lab key.

## Interpretation limits

This is a 30-minute paced exercise on one shared virtual disk, with checksums, fsync, synchronous commit and full-page writes enabled. It does not establish 24-hour stability, power-loss durability, production IOPS, replica catch-up, point-in-time recovery or the behavior of a large retained WAL backlog. The launcher monitors free space. A dedicated quota provides a stronger boundary. Checkpoint and vacuum settings are intentionally accelerated. The lab is an unpublished candidate.
