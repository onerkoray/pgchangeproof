# PgChangeProof 1.8.0 validation

On each server, all 59,904 mixed-workload increments matched the expected values of 18,464 distinct keys. The 99,840 timed reads all returned a valid row. All nine deliberately induced deadlocks produced exactly one victim. No uncommitted value appeared in the isolation probes.

## Workload results

Each major used its own fresh 10,000,000-row PostgreSQL cluster. The initial table and index occupied 1,078,214,656 bytes per server. The 54 timed rounds across three servers produced 299,520 reads and 179,712 updates. These counts exclude setup, warmups, lock probes, retries and reconciliation. The two latency columns show the median of the three round p95 values in milliseconds. Throughput is the median combined rate.

| Server | Readers | Writers | Read p95 ms | Write p95 ms | Ops/s |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 6 | 2 | 1.083 | 1.052 | 19,363 |
| 16.16 | 4 | 4 | 0.786 | 1.421 | 21,751 |
| 16.16 | 24 | 8 | 2.608 | 2.824 | 31,701 |
| 16.16 | 16 | 16 | 2.319 | 2.762 | 32,985 |
| 16.16 | 48 | 16 | 4.203 | 5.486 | 37,643 |
| 16.16 | 32 | 32 | 4.648 | 5.918 | 34,145 |
| 17.12 | 6 | 2 | 1.225 | 1.582 | 16,535 |
| 17.12 | 4 | 4 | 0.844 | 1.272 | 17,931 |
| 17.12 | 24 | 8 | 2.242 | 2.575 | 37,601 |
| 17.12 | 16 | 16 | 2.282 | 2.717 | 31,299 |
| 17.12 | 48 | 16 | 4.226 | 4.945 | 35,949 |
| 17.12 | 32 | 32 | 4.120 | 5.282 | 34,431 |
| 18.7 | 6 | 2 | 0.855 | 1.384 | 15,999 |
| 18.7 | 4 | 4 | 1.066 | 1.047 | 17,946 |
| 18.7 | 24 | 8 | 2.602 | 2.901 | 31,141 |
| 18.7 | 16 | 16 | 2.628 | 3.250 | 27,840 |
| 18.7 | 48 | 16 | 4.704 | 4.463 | 34,396 |
| 18.7 | 32 | 32 | 4.657 | 5.659 | 34,191 |

At 64 clients, increasing the write share from 25% to 50% increased write p95 and reduced combined throughput in all three samples. The largest observed change in write p95 was on PostgreSQL 18.7, from 4.463 to 5.659 ms. That contrast changes the workload mix. It does not establish a regression between PostgreSQL versions.

## Tail latency and variability

At 32 readers and 32 writers the median throughput figures are close. The round ranges overlap. On PostgreSQL 18.7 the slowest round was about 25% below the fastest. These samples cannot support a ranking of the database versions.

| PostgreSQL | Read p99 ms | Write p99 ms | Ops/s range | Shortest all-client overlap across all mixes (ms) |
| --- | --- | --- | --- | --- |
| 16.16 | 9.287 | 13.355 | 31,590 to 38,847 | 11.720 |
| 17.12 | 7.914 | 13.821 | 32,319 to 35,801 | 8.630 |
| 18.7 | 9.355 | 14.657 | 26,300 to 35,148 | 8.946 |

The p99 write latency exceeds twice the p95 write latency in every 50% write test with 64 clients. For workloads with a tight tail-latency budget, test a lower connection limit and a less concentrated write pattern separately. Compare p99 and completed updates per second on representative storage before adopting either change.

## Recovery and isolation

The table reports end-to-end deadlock resolution, transaction ages at the snapshot check and the time spent by the two successful waiting writers. Ages and waits are seconds. The probes use independent 200 ms lock timeouts.

| Server | Three cycles (ms) | Ages (s) | Waits (s) | Write / DDL (ms) | Joint polls |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 1006.877 / 1001.885 / 1009.364 | 30.077 / 30.077 | 29.671 / 29.671 | 201.067 / 200.781 | 292 |
| 17.12 | 1001.783 / 1008.337 / 1001.525 | 30.070 / 30.069 | 29.660 / 29.660 | 201.191 / 201.966 | 292 |
| 18.7 | 1002.638 / 1009.268 / 1001.608 | 30.028 / 30.027 | 29.620 / 29.619 | 201.213 / 200.601 | 291 |

Each deadlock victim returned 40P01. The survivor and ordered retry advanced each target counter once apiece. All six probes returned 55P03. The unrelated change was immediately visible to a fresh reader and invisible to both older snapshots. The failed DDL left no column. After one commit, one rollback and two waiter completions per server, the first three counters were 1,001, 1 and 1. Each table retained ten million rows with a final sum of 60,919. All three clusters reported cleanup. Separate wrong-major and SIGINT tests left six empty temporary directories.

## Evidence and limits

The [protocol](CONTENTION.md) explains how to reproduce the analysis. The directory contention-recordings holds one signed trace per major. The file docs/contention-180.json records per-round metrics, input digests and the lab signer. The comparison uses short, ordered trials on sequential native Linux clusters with temporary memory-backed storage. The hot set and deterministic key sequence exercise contention on part of the table. The results do not model physical disk durability, a full-table write pass, sustained saturation, vacuum pressure or a production service-level objective.

## Migration and delivery checks

Six new Docker rehearsals ran under Docker Engine 28.5.2 inside isolated Linux virtual machines with cgroup v2. On 16.16, 17.12 and 18.7 the backfill-first plan committed two steps and scored 25. The constraint-first variant rolled back with SQLSTATE 23502, zero committed steps and risk 75. All six receipts passed signature and cleanup checks. Replaying the signed matrix and mixed workload with the musl verifier produced byte-identical reports to Linux GNU.

All 33 offline preflight checks passed, including 63 Rust tests, 88 historical compatibility checks and 15 contention controls. The local Actions harness ran ten migration events and two release cases with recorded worker evidence. It blocked the mismatched PostgreSQL 18 input. The Linux and Windows GNU builds completed. Apple Silicon passed a cross-target cargo check. Windows and macOS execution, hosted Actions, branch rules and production signing remain outside this validation. The SBOM lists 147 components with zero unknown licenses.

The full snapshot contains lab binaries. The source archive excludes binaries and generated site files. Both inventories carry lab signatures. Use independently verified public keys. This build is an unpublished candidate.
