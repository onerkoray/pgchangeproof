# Concurrency lab

The 1.7.0 lab measures a specific failure mode. Removing a composite lookup index can turn a selective read into a large scan even when the operator still says Index Scan. A separate experiment measures blocked readers. All inputs are synthetic. The benchmark never accepts a database URL or executes submitted SQL.

## Review the included measurements

From the extracted Linux distribution set PCP_BIN to a trusted CLI. Supply a separately trusted keyring for independent verification. The default lab key identifies these bundled records.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -I scripts/stress_review.py > review.json
python3 -I scripts/stress_review.py --floor-us 2000 --relative-bps 3000 \
  --throughput-bps 2500 --lock-ms 150 > sensitivity.json
```

The reviewer requires three matching major versions, a single active signer, exact filenames, matching sample shapes and identical workload parameters. It verifies detached Ed25519 signatures over private copies before parsing. A malformed, incomplete or untrusted set exits 3. Exit 0 indicates a valid review, including when it finds a regression. No stress result can authorize a merge.

## Run a new series

Use an unprivileged account, a trusted PostgreSQL toolchain and a disposable working directory. Set PG16_BIN, PG17_BIN and PG18_BIN to directories containing matching initdb and postgres binaries. Use an external, dedicated lab signing key. Provision native binaries before running the test and keep unrelated loads quiet.

```bash
set -euo pipefail
mkdir fresh
for major in 16 17 18
do
  name="PG${major}_BIN"
  file="fresh/pg${major}.json"
  PATH="${!name}:$PATH" "$PCP_BIN" stress --pg "$major" \
    --rows 1000000 --clients 8,32,64 --repeats 5 --queries 64 > "$file"
  "$PCP_BIN" sign --file "$file" --key "$LAB_SECRET" --out "$file.sig"
done
python3 -I scripts/stress_review.py --store fresh --pubkey "$LAB_PUBLIC"
```

The stress command accepts 100,000 to 2,000,000 rows, one to four strictly increasing reader counts from 1 through 64, 3 to 7 rounds and 32 to 128 lookups per reader per phase. Use the full default profile for comparisons with the bundled run. For a quick functional check use 100,000 rows, four clients, three rounds and 32 queries. Use a separate output directory for each series. Budget space for the cluster, WAL, temporary files, indexes and signed output.

## Workload design

The CLI creates a disposable loopback cluster with random SCRAM credentials, 76 connection slots and 128 MiB of shared buffers. Those settings apply only to stress runs. Ordinary rehearsals keep the original settings. The database holds an unlogged events table with a 64-byte text payload, a tenant index and a unique tenant and slot index. Each full tenant contains 16,384 rows. Each reader uses a separate read-only session. The builder creates the fixture, removes the composite index and recreates it.

For each concurrency level the same deterministic key sequence is read four times in each round. Each phase warms up each reader with four unmeasured lookups. Workers announce readiness before timed dispatch. Every returned amount is checked. An exception aborts the run. The CLI prints the report only after readers and the disposable cluster have been dropped.

| Phase | Purpose |
| --- | --- |
| Baseline | Establish the indexed reference. |
| Control | Repeat without any schema change. |
| Index removed | Measure the fallback path after dropping the unique index. |
| Restored | Recreate the index and measure recovery. |

The plan probe samples one representative key before removal, during the change and after recovery. The report contains operator class, whether the expected index was used, rows removed by filter and shared hit plus read blocks. It excludes literal plans, database URLs, SQL text and data values. The remaining tenant index helps isolate the cost of filtering within a tenant.

## Interpret a comparison

Individual latencies cover client-side query execution, result decoding and value checks. Window throughput is completed lookups divided by elapsed dispatch-to-join time. Each window reports nearest-rank p50, p95 and p99. Displayed values are medians of window statistics. A paired delta is measured within a round. The median of those deltas can differ from the difference of two medians. Signed measurements retain the individual microsecond samples in worker order.

- Latency degradation is candidate p95 minus baseline p95. The default threshold is the largest of 1,000 microseconds, 20 percent of median baseline p95, three times the baseline median absolute deviation and three times the paired delta median absolute deviation.
- Capacity loss is the drop in queries per second divided by the paired baseline rate. The default threshold is the larger of 2,000 basis points and three times the median absolute deviation of paired losses.
- A regression requires a median above the threshold and at least two thirds of the rounds strictly above it. Equality stays inside the limit. A noisy comparison or an isolated breach produces an unstable result. Either metric can flag the comparison. No versions or client counts are pooled.

## Read the lock drill

After the final round of each tier the builder holds ACCESS EXCLUSIVE, confirms every pending AccessShareLock through pg_locks, waits another 120 milliseconds and rolls back. One timed query per reader includes scheduling, waiting and execution. Each reader must complete another successful query after rollback. The reported p95 is end-to-end latency. The intentional hold and its 100 ms review budget are separate from migration latency and capacity measurements.

## Limits

These are sequential local experiments with a fixed phase order, synthetic point reads, a warm working set and no production traffic. Scheduling, caching, index rebuilds and shared hardware can affect timings. A noisy control warrants a repeat on a dedicated runner. Results do not rank PostgreSQL releases, measure production limits or establish write-heavy performance. Use signed Docker receipts and the full policy gate for migration admission.

## Explain a real receipt

Use the signed archive with its independently established manifest digest. The CLI checks the digest and signature before emitting any advice. The example uses an included laboratory fixture.

```sh
d=qualification-recordings/docker18/rejected
python3 -I scripts/advice.py --record "$d" \
  --sha256 "$(cat "$d/manifest.sha256")" --pubkey keys/evidence-2.4.0.json
```

Recommendations cover partial commits, null constraints, protected data, schema drift, scan changes, lock budgets, inverse checks and telemetry gaps. A single-run latency warning requests repeated measurements. Recommendations are deterministic, advisory and never apply a migration or modify a policy.
