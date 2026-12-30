# Mixed workloads and lock recovery

Use **Dashboard → Mixed workload** to inspect read and write latencies for the same interval. Select a server for its deadlock and isolation results. The three experiments run in sequence on one disposable database per PostgreSQL major. Deadlocks are induced deliberately after the timed workload. Their frequency says nothing about the probability of a production deadlock.

## Replay offline

Use Python 3.11 or later and a trusted 1.8.0 CLI. Set PCP_BIN to your own release build when using the source archive.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -I scripts/contention_review.py
python3 scripts/test_contention.py
```

The CLI verifies each detached signature over an in-memory snapshot copied to a private directory before JSON parsing. The Python reader requires one signer across the pinned PostgreSQL 16, 17 and 18 profile. It checks the sample counts, overlap, key cardinality, counter totals and transaction outcomes. It recomputes the statistics from individual timings. The per-key database comparison runs in Rust on the live cluster. The signed summary records its outcome and cardinality, without a database dump. Independent trust requires an externally pinned key and verifier.

A valid review exits 0 and prints `pgchangeproof.contention-review/1`. Incomplete, malformed, mixed-profile or untrusted recordings exit 3. The result always has `admission=false`. A latency number has no power to permit a migration.

## Run a new series

Use an unprivileged Linux account on a disposable host. Set PG16_BIN, PG17_BIN and PG18_BIN to trusted tool directories. Place the lab signing key outside the repository. Allow at least 4 GiB of free temporary storage for each active full run and capacity for 76 database connections. Run one server at a time. Keep the results directory outside a signed extraction.

```bash
set -euo pipefail
mkdir fresh
for major in 16 17 18
do
  name="PG${major}_BIN"
  file="fresh/pg${major}.json"
  PATH="${!name}:$PATH" "$PCP_BIN" contention --pg "$major" > "$file"
  "$PCP_BIN" sign --file "$file" --key "$LAB_SECRET" --out "$file.sig"
done
python3 -I scripts/contention_review.py --store fresh --pubkey "$LAB_PUBLIC"
```

The live runner starts initdb and postgres on loopback with temporary SCRAM credentials, 128 MiB shared buffers and JIT disabled. It uses a logged heap, a primary key and 32 bytes of synthetic payload per row. Fillfactor is 90. Setup and ANALYZE precede measurement. There is no supplied SQL, production connection or external dataset.

## Measure concurrent access

Each server has 10,000,000 rows. Cohorts run in ascending order with 8, 32 and 64 sessions. First 25% and then 50% of the sessions write. A separate connection per worker executes one prepared statement at a time. Readers use a read-only role. Writers atomically increment an integer and return its new value. Every statement runs in its own transaction.

Each mix has three rounds with 256 timed statements per client per round. Each worker warms one lookup, reports readiness and waits for the start signal. A round requires a positive intersection across all client intervals. This shows overlap of client lifetimes without claiming simultaneous CPU execution. The test has no think time or externally paced arrival rate.

For zero-based worker w, operation i and round r, one request in four targets `11 + (w + i/4 + r) mod 32`. All other requests target `43 + (104729w + 104743i + 1000003r) mod (rows - 42)`. Keys 1 through 10 are reserved. The workload samples the table. Repeated touches are intentional. After all rounds the runner scans every nonzero counter and checks both the key and count against an expected map before running the lock tests.

A latency is the client round trip in integer microseconds. Per round, sort each role separately and use nearest rank `ceil(p × samples / 100)`. Throughput is the combined operation count divided by wall time from release through worker joins, rounded down. The displayed statistics are medians of three round statistics. Read, write and throughput medians can come from different rounds.

## Recover from a deadlock

Two transactions take the rows 4 and 5 in opposite orders. Each has a six-second lock timeout. The test requires one SQLSTATE 40P01, one explicit rollback and one successful commit. Each counter must increase exactly once. A single retry replays both operations in ascending key order. Both counters must then show a second increment. Three independent cycles leave both counters at six.

For application code, use a consistent lock order, roll back the full failed unit and retry only if all side effects are safe to repeat. Bound retries and collect diagnostics separately from application data.

## Observe long transactions

Two REPEATABLE READ holders each increment a different row by 1,000 and keep the change open for at least 30 seconds. A third session sees both prior values. An unrelated update on row 3 commits and becomes visible to a fresh read, while both original snapshots retain zero. A conflicting update and an ALTER TABLE each hit the configured 200 ms lock timeout with SQLSTATE 55P03.

Two more writers wait for the original owners. The observer polls pg_blocking_pids every 100 ms. It must identify both owner and waiter pairs in the same polling iteration. Holder A commits, holder B rolls back and both writers increment their row. The expected values are 1,001, 1 and 1. The column from the failed DDL must be absent. Across the full table the final count stays at ten million and the sum is 59,904 + 12 + 1,003 = 60,919.

The release reviewer requires each waiter to report at least 29 seconds and each holder at least 30 seconds. The timeout probes run before the waiters start. A heavily delayed test host can therefore require a fresh measurement. Keep long-running work outside migration transactions where possible. Inspect lock queues and size transaction and lock budgets for the actual service.

## Failure paths

Use `python3 scripts/test_contention_live.py --pg 17` with the matching PostgreSQL tools on PATH to check interrupted startup and server-major rejection. The live controls use a dedicated temporary directory and require no remaining files. SIGKILL, host failure and power loss do not allow normal cleanup. Use a disposable temporary volume.

See [validation](VALIDATION-1.8.0.md) for the recorded runs and [concurrency lab](STRESS.md) for the distinct historical index regression experiment.
