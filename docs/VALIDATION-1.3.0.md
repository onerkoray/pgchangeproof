# Validation report · PgChangeProof 1.3.0

24 December 2026 · Unpublished candidate · Synthetic laboratory workloads

## Decision

Keep calibration advisory during a pilot. The engine detected both induced regressions on every server, but a single default threshold left many unchanged workloads unresolved. A 5 ms floor classified all controls within tolerance and missed the smaller index regression. Use a service-specific latency budget, independent data and repeated measurements before enforcement.

## Native paired measurements

The fixture contains 1,000 accounts and 15,000 orders. One account has 5,010 orders and the others have ten each. Each server ran five rounds of a single-client control, four-client control, dropped index and injected delay. The three server versions ran concurrently in this first batch. A second batch ran five four-client control pairs per major, one version at a time. There are 75 native receipts. Baseline and post each have 120 requests per probe across four queries. The latency series excludes warmup, the migration window and explicit profiling queries.

| PostgreSQL | Count query p95 change after index loss | Pairs above limit | Typical count plan cost ratio, first trial | Lookup p95 change after 20 ms delay |
|---|---:|---:|---:|---:|
| 16.16 | +4.473 ms | 4/5 | 8.3105× | +21.215 ms |
| 17.12 | +2.664 ms | 5/5 | 8.2472× | +20.906 ms |
| 18.7 | +3.003 ms | 4/5 | 8.2155× | +20.931 ms |

Each latency value is the median of five paired p95 differences. The plan ratios describe a single parameter slot. The latency series uses a seeded key schedule and covers all requests for the probe. Neither measure ranks database versions. The default comparator used a 1 ms floor, 20 percent relative allowance and the observed noise allowance. See [the model](CALIBRATION.md) and [machine-readable results](matrix-130.jsonl).

## Why multiple probes and parameters matter

The primary balance lookup retained its index. On the order count query the frequent key moved from a bitmap access path to a sequential scan. Its cost ratio was approximately 1.27×. Both typical parameters moved from Index Only Scan to Seq Scan with cost ratios above 8×. A check limited to the primary query or the frequent key would miss the twofold cost violation.

For the recent orders query, the typical-key plans lost an explicit Sort node and gained Materialize. Estimated cost still rose more than threefold. The regression test checks the observed direction of this change. The separate delay fixture changed latency while leaving plan cost unchanged. A clean plan comparison alone cannot establish acceptable performance.

## Threshold sensitivity

The same 75 signed runs were evaluated four times. The controls consist of three schedules, four queries and three majors, giving 36 query series. The two rightmost columns count sustained regressions on the targeted query across three majors. Each row uses the same 20 percent relative allowance and noise calculation.

| Absolute floor | Controls within tolerance | Unstable controls | Count after index loss | Delayed lookup |
|---:|---:|---:|---:|---:|
| 1 ms | 6/36 | 30/36 | 3/3 | 3/3 |
| 2 ms | 24/36 | 12/36 | 3/3 | 3/3 |
| 5 ms | 36/36 | 0/36 | 0/3 | 3/3 |
| 10 ms | 36/36 | 0/36 | 0/3 | 3/3 |

No control was classified as a sustained regression. At the 1 ms setting, 8 of 12 isolated control series remained unstable, compared with 12 of 12 four-client series under shared load. The result is descriptive. The schedules ran at different times. These trials do not isolate the causal effect of contention. The 2 ms setting would be a useful candidate for a separate holdout experiment. No threshold was changed to force an approval.

## Docker admission and uncertainty

Linux QEMU guests ran Docker Engine 28.5.2 with cgroup v2, trueup 0.8.2 and the Linux CLI identified in [preflight](v1-preflight.json). Every exported trial required an empty container list after execution. The first PostgreSQL 17 trial returned 3. Reader wait evidence was marked unknown despite eight polls and an observed maximum wait of 85,043 microseconds. This receipt is retained under `calibration-recordings/docker17/index_loss-initial`. The three-major gate must block when supplied with that observation.

The PostgreSQL 17 repeat ran alone in a new guest with the same input, policy, CLI and worker contents. Docker assigned a new local image identifier on import. It passed the base policy. With all three final Docker receipts the example review policy allows the migration without the profile veto. Enabling a cost ceiling of 20,000 basis points returns 1 with a violation on every version. The threshold check also covers the exact upper boundary. These four trials verify capture and policy behavior under emulation. They are excluded from the native latency comparison.

## Reproduction and platform coverage

- [Matrix](matrix-130.jsonl) contains 15 paired groups and a Docker decision summary. The GNU and musl Linux builds produced byte-identical reports. All 79 signed receipts cover 12 parameter and query combinations each, or 948 before-and-after comparisons. All explicit inverses verified. Expected failures remain failures in the original policy.
- [Calibration checks](calibration-controls.txt) cover the repetition floor, duplicate receipts, signer, manifest, engine input and runtime consistency, parameter validation, redaction and the cost gate. The earlier [1.2.0 matrix](matrix-120.jsonl) was replayed unchanged.
- [Preflight](v1-preflight.json) includes formatting, Clippy, [workspace tests](v1-rust-tests.txt), compatibility checks, release tests and four workflow audits. The offline workflow also runs the new matrix and contract tests. The SBOM lists 147 components and no unclassified licenses.
- The Windows x86-64 GNU build was cross-compiled. The Apple Silicon workspace passed Cargo check for all targets. No native Windows or macOS execution was performed. Live Docker rehearsals ran on Linux.
- [Local Actions results](actions-130.txt) cover six simulated events with recorded inputs and real local artifact actions. The local harness substitutes checkout and live rehearsal. Hosted runners, real repository permissions and production signing remain untested.
- [Offline browser results](browser-130.txt) cover the workload dashboard, evidence catalogue, Ed25519 verifier and responsive layouts. The site is unpublished. The evidence and distribution keys are temporary lab identities with separate roles.

To reproduce the signed analysis offline, follow [the calibration guide](CALIBRATION.md). To qualify a production deployment, run the same probes and independent controls on the target infrastructure, confirm the service budget on a holdout dataset and follow [the launch checklist](OSS-LAUNCH.md).

The final local preflight passed 22 of 22 steps. The Rust suite passed 60 tests. All 10 new calibration integration tests passed. All six local workflow cases produced the intended outcomes, including intentional denials. The browser suite passed at 390 and 1366 pixels with no external requests. The local Linux release rebuild matched the executable used by the Docker guests byte for byte.

The source-only archive omits bin, dist and generated HTML. The full archive adds those assets. Both include the signed fixtures, Markdown specifications, validation logs, SBOMs and signed file inventories. Verify a fresh extraction before running preflight, which regenerates reports. Historical reports record earlier lab runs. Shared build and preflight logs now describe 1.3.0.
