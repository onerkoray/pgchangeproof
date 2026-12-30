# Durability and WAL

Use **Dashboard → Durability** to review thirty minutes of writes on each server. Select a metric, drag the time slider or use its arrow keys. Select a server to see recovery, disk and maintenance results. All clocks are relative. The dashboard uses signed lab data verified at build time. Exported JSON is a review copy.

## Reproduce the report offline

Use a trusted Linux verifier from a reviewed build. The examples use the executable from the full snapshot. For a source build, point PCP_BIN to the release binary instead. Verify the public key through a separate trusted channel.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -I scripts/endurance_review.py > review.json
cmp review.json docs/endurance-190.json
python3 scripts/test_endurance.py
```

The reviewer authenticates all three workload traces, three WAL occupancy traces and a set manifest before accepting the combined report. It verifies bounded private copies and parses the exact bytes that passed verification. It rejects duplicated JSON keys, wrong versions, unexpected fields, counter resets, partial windows, altered ranks, mismatched totals, an invalid recovery outcome and mixed signers. The signed manifest pins the six file digests and their PostgreSQL versions. The binding is made after capture. It cannot independently prove the operator selected simultaneous measurements.

A successful replay returns 0. Invalid or incomplete inputs return 3 without printing partial results. A shorter signed run can be checked with an explicit duration. It cannot qualify as the release profile. All endurance reports have `admission=false`. Merge decisions continue to require Docker evidence.

## Run the complete experiment

Use a disposable Linux account with trusted executables. Export PCP_BIN and PG16_BIN, PG17_BIN and PG18_BIN. Each server directory must contain its own postgres, initdb and pg_ctl. The host needs GNU stat and dd, direct reads and a writable local ext-family, XFS, Btrfs or ZFS volume. Plan at least 2 GiB of free space for the three small clusters and working files. Keep the lab separate from active application data. An external disk quota or ephemeral VM provides a stronger resource boundary.

```sh
umask 077
export LAB_OUT="$PWD/runs/endurance"
mkdir -p runs
python3 -I scripts/run_endurance.py --out "$LAB_OUT"
```

The destination must be new. The launcher creates one private scratch parent per major, starts all three servers and starts metadata observers about two minutes later. It checks free space while running and signals surviving children if another job fails. Only a complete successful collection writes COMPLETE. The collection contains no key material. To run a fast functional check, choose a different output directory and use `--seconds 30`. This omits the separate 25-minute observer.

## Sign a new collection

Review the measurements before signing. Set LAB_SECRET and LAB_PUBLIC to separate paths for a dedicated lab key and an independently obtained public key or keyring. Keep the signing key outside the workspace. The following example assumes a completed 1,800-second run on a trusted station.

```sh
set -eu
test "$(cat "$LAB_OUT/COMPLETE")" = 1800
for folder in workload space
do
  for major in 16 17 18
  do
    file="$LAB_OUT/$folder/pg$major.json"
    "$PCP_BIN" sign --file "$file" --key "$LAB_SECRET" --out "$file.sig"
  done
done
manifest="$LAB_OUT/workload/set.json"
python3 -I scripts/endurance_review.py --store "$LAB_OUT/workload" \
  --wal-store "$LAB_OUT/space" --pubkey "$LAB_PUBLIC" --prepare-set > "$manifest"
"$PCP_BIN" sign --file "$manifest" --key "$LAB_SECRET" --out "$manifest.sig"
python3 -I scripts/endurance_review.py --store "$LAB_OUT/workload" \
  --wal-store "$LAB_OUT/space" --pubkey "$LAB_PUBLIC"
```

For the independent 30-second smoke traces use `python3 -I scripts/endurance_review.py --store endurance-smoke --seconds 30`. A custom workload store without a WAL store always returns a diagnostic profile.

## What runs on disk

The Rust CLI provisions an empty, checksummed cluster in a unique subdirectory of the scratch parent. It binds to loopback with temporary SCRAM credentials, disables Unix sockets and verifies the actual data directory. There is no external database URL or user-provided SQL. The bootstrap connection has administrative rights only inside the disposable cluster.

The server uses fsync, synchronous commit, full-page writes, autovacuum, data checksums and I/O timing. The test verifies the durability settings after each start. Shared buffers are 16 MiB, the checkpoint timeout is 60 seconds and the completion target is 0.5. The minimum and maximum WAL settings are 32 and 96 MiB. The maximum is a soft checkpoint target. Autovacuum wakes every two seconds and the ledger has a vacuum scale factor of 0.01 and threshold of 50. These settings deliberately exercise maintenance on a small fixture. They are not deployment recommendations.

Each server loads 100,000 rows with integer keys, counters and 180 bytes of payload, a primary key and fillfactor 75. Four sessions update disjoint partitions. With zero-based worker w and operation i the key is `1 + w + 4 × ((i × 7919) mod 25000)`. Each worker visits every key in its partition before repeating. Each UPDATE increments a counter in autocommit mode and returns its value. Acknowledgement must match the expected visit number. Sessions sleep 25 ms between transactions. The ceiling is about 160 updates per second before execution costs. This is a paced stability test.

The runner verifies each key and counter before the first crash, then repeats the full check after both restarts. The signed trace contains counts, timings and successful verification results. It does not contain credentials, SQL, database contents, server logs or local paths.

## Interpret the measurements

| Measurement | Definition |
| --- | --- |
| Update p95 | Nearest rank on individual client round trips in microseconds. The overall p95 pools every update. |
| Throughput | Acknowledged updates divided by elapsed client time including pacing. |
| Trend | Difference between the medians of the first and last ten window p95 values, relative to the first median. |
| WAL generated | Delta of wal_bytes. The database also records record count and full-page images. |
| WAL sync | PostgreSQL 16 and 17 use pg_stat_wal. PostgreSQL 18 sums WAL fsync counters and timings from pg_stat_io. |
| Checkpoints | PostgreSQL 16 uses pg_stat_bgwriter. PostgreSQL 17 uses pg_stat_checkpointer. On 18 num_done distinguishes completed checkpoints from requests and timers. |
| Forced checkpoint | Wall time of one explicit CHECKPOINT at the end, measured separately from cumulative server write and sync time. |
| Autovacuum | Delta of completed automatic vacuums on the ledger. Dead tuples are sampled estimates. |
| Block reads | Database block reads can hit the OS page cache. Server timing includes that effect. |
| WAL occupancy | Logical and allocated segment-file bytes at 15-second intervals, including recycled files. Only regular 16 MiB segment files are counted. |

The baseline follows data loading, an initial checkpoint and a stats flush. Sixty 30-second windows cover the sustained workload. A final snapshot follows the reconciliation scan and the forced checkpoint. This final interval is included in totals and excluded from the chart. The recovery cycles happen after the measurement baseline and final snapshot have been captured. PostgreSQL statistics can lag events. Charts do not establish causality.

The observer reads metadata for 101 samples spanning 25 minutes of the active run. It checks directory ownership, directory identity and two consecutive directory listings. File names and WAL contents never enter the report. The independent clock starts later than the workload. The observed peak is a sampled value and can miss transient spikes. No archiver, replication slot or standby retains WAL in this experiment.

## Disk probes

Before initialization each process writes 16 MiB of random data to the scratch volume, calls sync_all and measures elapsed wall time. GNU dd reads the file with direct I/O. The CLI compares every output byte. The read measurement includes process launch and transfer to the verifier. A separate file receives 128 sequential 8 KiB writes with sync_data after each write. The reviewer recomputes sync latency ranks and the two short transfer rates. Storage virtualization, shared queues and host caching affect all three tests.

## Immediate shutdown and recovery

Each cycle starts with a checkpoint. The runner commits a unique marker, leaves a second transaction open with a negative marker and changes to 1,000 counters, then requests a WAL segment switch. It verifies that the data directory PID matches its own running postmaster before invoking pg_ctl in immediate mode. The runner requires a shutdown log entry, WAL redo start and completion on restart, normal read-write operation and matching settings.

The first restart must contain marker 1. The second must contain exactly 1 and 2. Neither may contain the negative marker or the uncommitted increments. Recovery time runs from starting the new postmaster to successful connection and settings validation. Stop time and the full counter scan are separate. This is a server-process crash test on a surviving host. It cannot certify storage flush guarantees, hardware power-loss safety, backup restoration or failover.

## Failure handling

Run `python3 scripts/test_endurance_live.py --pg 17 --scratch runs` with PostgreSQL 17 first on PATH to check wrong-major rejection and interruption. The tests require cleanup of the generated cluster and preservation of a pre-existing sibling file. An unexpected host termination can prevent cleanup. Use a disposable volume and check for active processes before recycling it.

See the [validation report](VALIDATION-1.9.0.md) for the exact test boundaries and results. Use the [mixed workload](CONTENTION.md) for lock contention and deadlock experiments.
