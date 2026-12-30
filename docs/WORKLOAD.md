# Workloads, lock evidence and contracts · 0.2.1-m2

## Recorded matrix

23 December 2026 · Linux x86-64 · PostgreSQL 16.16 and 17.12 · trueup 0.8.2

Each major has eleven native records, four Docker records and a separate negative baseline check. All 30 published decisions matched expectations. A false starting assertion separately triggered exit 4 on each major without publishing a bundle. All 34 Rust tests passed. A headless browser exercised the 30 profiles at widths 390 and 1366 px. Earlier M1 and migration-only M2 recordings are a separate regression suite.

| Scenario | Expected result | Decisive observation |
|---|---|---|
| clean | Pass | Four distinct clients complete both paired schedules. |
| blocked | Fail | An exclusive writer lock queues all readers. Maximum sampled waits were 661652 µs on PG16 and 640828 µs on PG17 in Docker. |
| slower | Fail | A 35 ms synthetic delay affects orders. Post p95 exceeds 20 ms and the relative increase exceeds 50%. |
| orphan | Fail | A removed foreign key permits one orphan. A count and a boolean detect it while protected account rows still match. |
| incomplete | Inconclusive | Null, multiple rows, no rows, int4 in place of int8 and float8 in place of numeric are unknown. |
| deadline | Inconclusive | A 300 ms post window leaves 170 of 240 requests unissued on each major in these native runs. |
| timeout | Fail | 16 query cancellations on each major under the induced conflicting lock. |
| metadata | Fail | Exact text and timestamp expectations detect a change. |
| small | Inconclusive | The plan demands 150 successes from a schedule of 120. |
| slower2 and slower3 | Fail | Two additional fresh paired native trials per major. |

The first four scenarios ran both natively and inside Docker Engine 28.5.2 on isolated QEMU guests. Guest receipts confirmed two CPUs, 1024 MiB RAM, 96 PIDs, 512 MiB tmpfs, loopback-only networking and cleanup. The host independently verified the exported manifest pins. Docker reported unavailable swap accounting. A preliminary test revealed that early connection teardown could turn a clean run into an unknown lock observation. The readers now stay connected through the final poll. All packaged workload records were obtained after this correction.

## Reading the measurements

Native order-query post p95 across three fresh pairs was 35.519 to 37.343 ms on PG16 with median 35.703 ms and 35.699 to 36.432 ms on PG17 with median 36.017 ms. No samples were pooled across repetitions or probes. These results exercise a deliberately injected delay. They cannot rank engines, predict production latency or measure maximum throughput.

Plan version 2 requires an execution section, a workload and max_regression_bps. Start with examples/load/clean.json. Up to eight closed-loop clients share each case's fixed request budget. Each case uses one bound int4 input in the range 1 through keys and returns one non-null bigint. The primary probe and up to three extra probes have equal frequency. The seed controls the key sequence and case order. Each client executes every Nth key where N is concurrency. Every session confirms the probe role and read-only mode. Steady windows exclude warmups. The observer and each reader must report readiness before the writer starts. A migration window runs until writer completion plus cooldown or a bound. Its request count is variable. Slower clients issue fewer requests. A deadline stops new requests and an in-flight call can continue up to its own timeout.

Each window reports per-client attempt counts, successful latency samples, errors, SQLSTATE 57014 cancellations, unissued fixed requests and elapsed microseconds. Timeouts are included in errors. A truncated window cannot pass. The nearest rank is ceil(0.95 × N) after sorting. Insufficient samples or a zero baseline produce an unknown relative result. Comparison uses widened integer products before basis-point rounding. An observed failure dominates missing information. The control plans use a loose relative cap to isolate semantic failures. The dedicated regression plan uses a 5000 bps limit. These are experiment policies, not suggested service objectives.

The sampler joins pg_stat_activity and pg_locks with pg_blocking_pids for the owned reader PIDs. Output contains reader ordinals, writer-blocked polls, wait mode, lock type and allowlisted relation names. It excludes raw PIDs and query text. The maximum is a sampled lower bound using PostgreSQL waitstart. The host monotonic clock tracks poll gaps. Missing mappings, an unknown timestamp, fewer than two polls or a gap over 250 ms block a pass. The 100 ms reader threshold is independent of SQL cancellation. Short waits may go unseen.

Assertions must return one non-null, type-correct cell. Baseline and candidate preconditions must agree and hold. Supported expectations are boolean, int64, text, decimal and UTC timestamps. Decimal equality uses PostgreSQL numeric, with no float conversion. UTC expectations use whole-second ISO 8601 values ending in Z and exact timestamptz comparison. SQL values and expectations stay outside the observation bundle. The version 2 input hash extends the previous ordered hash list with extra probe files.

## Reproduction

Run scripts/test_workload.py --pg 16 or --pg 17 with Python 3.10+. Add --native --record runs/local16 to perform live tests with matching PostgreSQL tools and trueup on PATH. For Docker add --image "$image" --record runs/docker16 using the image builder documented in README.md. Keep the output path new. The native matrix includes an intentionally invalid baseline. The Docker matrix uses the first four scenarios. Build HTML and CSV from pinned evidence with scripts/workload_report.py.

The archive contains the exact unsigned runner used for live workload testing. Rebuilding after adding test modules yielded an identical executable .text section and different full-file bytes. Reproducible binary builds remain open. For tamper detection keep the original digest independently. Shared pins do not authenticate a publisher.
