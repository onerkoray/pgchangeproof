# PgChangeProof 1.7.0 validation

The composite index removal triggered a regression in both p95 latency and throughput on all nine combinations of server and reader count. Even the fallback used an Index Scan. The representative query filtered 16,383 additional rows and its median shared block count rose from 4 to 236. Rebuilding the composite index returned the probe to 4 blocks. Keep both lookup keys covered until a replacement index has been measured.

## Scope

Three separate native lab clusters were run sequentially. Each contained one million synthetic rows. Eight, 32 and 64 clients each ran 64 timed queries per phase for five rounds. There were 399,360 timed point lookups across the four phases, excluding warm-ups and 312 separate lock-drill queries. The workload is read-only during each measured window. Schema changes occur between windows.

## Median window p95 in milliseconds

| PostgreSQL | Readers | Indexed | Control | Index removed | Restored | Lock drill |
| --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 8 | 1.187 | 1.208 | 15.750 | 1.692 | 126.320 |
| 16.16 | 32 | 4.380 | 3.403 | 41.429 | 3.298 | 133.351 |
| 16.16 | 64 | 5.696 | 5.284 | 90.541 | 5.742 | 159.096 |
| 17.12 | 8 | 1.163 | 0.983 | 12.709 | 1.433 | 127.667 |
| 17.12 | 32 | 3.600 | 3.401 | 42.478 | 3.327 | 132.136 |
| 17.12 | 64 | 6.907 | 6.580 | 87.094 | 5.590 | 152.511 |
| 18.7 | 8 | 1.308 | 1.085 | 13.709 | 1.233 | 128.174 |
| 18.7 | 32 | 3.432 | 3.196 | 39.597 | 3.143 | 129.431 |
| 18.7 | 64 | 5.534 | 5.233 | 82.019 | 6.402 | 139.860 |

## Throughput in queries per second

The last column uses the median of within-round percentage losses. It is computed independently from the median query rates.

| PostgreSQL | Readers | Indexed | Index removed | Restored | Paired loss |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 8 | 10,814 | 806 | 12,376 | 92.65% |
| 16.16 | 32 | 18,882 | 1,478 | 15,837 | 92.17% |
| 16.16 | 64 | 22,550 | 1,523 | 21,401 | 93.41% |
| 17.12 | 8 | 12,363 | 866 | 11,534 | 93.71% |
| 17.12 | 32 | 20,014 | 1,534 | 19,767 | 92.51% |
| 17.12 | 64 | 20,892 | 1,589 | 22,177 | 92.73% |
| 18.7 | 8 | 15,356 | 938 | 11,854 | 94.12% |
| 18.7 | 32 | 20,669 | 1,501 | 22,476 | 92.86% |
| 18.7 | 64 | 23,833 | 1,628 | 21,864 | 93.43% |

## Interpretation

All 45 changed p95 pairs exceeded their noise-adjusted thresholds. The review classified seven of nine unchanged comparisons and eight of nine restored comparisons as unstable when considering both latency and throughput. None of the control or restored comparisons was classified as a regression. The data supports an index-loss finding. It does not establish complete performance recovery. Repeat on a quiet host before setting production thresholds.

Every reader was observed waiting on an exclusive lock in each separate lock drill. After a deliberate 120 ms hold the builder rolled back. All blocked lookups and follow-up reads completed. The lock column includes scheduling, waiting and query time. Do not use these values as queue or production latency estimates.

## Migration evidence

Six separate Docker rehearsals tested backfill before constraint and constraint first on PostgreSQL 16, 17 and 18. The first case committed both steps and scored 25. The second recorded SQLSTATE 23502, rolled back and scored 75 on every server. Each archive passed signature verification and cleanup checks. The recommendation tool flagged the null constraint only in the failing variant. Additional signed historical fixtures cover partial commits, catalog drift, index-to-sequential scans, data loss and inverse failures.

## Reproduce the checks

Read the [stress protocol](STRESS.md) before rerunning. The three signed raw files are under stress-recordings. The analysis in docs/stress-170.json contains individual paired changes, thresholds, advice and input digests. The raw signed samples establish the source of the measurements. The dashboard JSON export is a derived summary. The Docker matrix is recorded separately in docs/matrix-170.jsonl.

## Release boundaries

This is an unpublished candidate with lab signatures. CI is exercised locally using act, stored Docker evidence and synthetic companion targets. Hosted branch protections, real attestation issuance, production release signing, native Windows and macOS execution and production database loads remain outside this run.

## Sensitivity and quality checks

A second replay used a 2 ms absolute floor, 30 percent latency tolerance, 25 percent throughput budget and 150 ms lock budget. All nine index-loss comparisons still reported a regression. Five controls and six restored comparisons remained unstable. This sensitivity check reused the same signed samples and is not an independent experiment.

The local run passed 30 preflight checks including 61 Rust tests and 12 stress and advice tests. The latter include altered signatures, incomplete samples, boundary equality, quorum, outliers and historical migration outcomes. Six invalid workload argument sets and a server major mismatch were rejected without a measurement document. Linux GNU and musl generated identical signed-matrix replays. Windows GNU was cross-compiled. The Apple Silicon target passed Cargo check.

Chromium checked both 390 and 1366 pixel layouts, all three reader counts, all four metrics and all three comparisons. The exported JSON matched the CLI report. The local Actions harness exercised ten migration cases and two release cases. See docs/v1-preflight.json, docs/stress-controls.txt, docs/browser-170.txt, docs/actions-170.txt and docs/release-actions-170.txt.
