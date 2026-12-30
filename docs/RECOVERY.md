# Replication and recovery

The campaign answers two questions. Can a single cluster sustain a paced day of updates and reconcile all acknowledgements after a crash? Can fresh clusters reproduce a specific transaction boundary from a standby, a physical backup, a logical dump and archived WAL?

## Review existing evidence

The daily commands below replay the completed 24-hour campaign in `daily-240/`. They fail if a receipt or the campaign key is missing. For the smoke and HA reviews, follow the [high availability guide](HA.md).

Run these commands from an extracted snapshot with a trusted CLI. In a source build, set PCP_BIN to the absolute path of the release executable instead. No server, network or private key is needed.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -I scripts/recovery_review.py > review.json
cmp review.json docs/recovery-240.json
python3 scripts/test_recovery.py
```

The default review requires three 1,440-minute receipts and nine recovery drills. Each receipt and the ordered set manifest has a detached Ed25519 signature. The reviewer verifies the exact bytes, checks the key identity and recorded PostgreSQL version, rejects duplicates and recomputes state digests from the known data generator. A signed one-minute fixture is available for negative tests.

```sh
python3 -I scripts/recovery_review.py --store soak-smoke --drills soak-smoke/drills --minutes 1 --rounds 1
```

A short run always reports daily_profile false. Native lab results always report admission false. Neither the dashboard nor a good recovery result can override a failed migration decision.

## Run a fresh campaign

Use Linux as an unprivileged account with a private disk-backed directory, a readable process status filesystem and sufficient free space for three clusters, a primary, replicas, temporary copies and WAL. Reserve several GiB. Use ext4, XFS, Btrfs or ZFS. Keep the machine awake. Avoid system-wide PostgreSQL wrappers. Each supplied directory must contain the matching PostgreSQL server and client tools, including pg_waldump and pg_verifybackup. Use a trusted executable search path.

Set PG16_BIN, PG17_BIN and PG18_BIN to the respective bin directories. Set RESULT to a new absolute path outside this repository, under a private parent. Start with smoke, then supply a different directory and select daily. The optional canary profile runs for ten minutes with three drills per server. Select it with `--profile canary` and replay it with `--minutes 10 --rounds 3` and the corresponding directory and key arguments.

```sh
python3 -I scripts/run_resilience.py --profile smoke --output "$RESULT" \
  --pg16 "$PG16_BIN" --pg17 "$PG17_BIN" --pg18 "$PG18_BIN"
python3 -I scripts/recovery_review.py --minutes 1 --rounds 1 \
  --store "$RESULT/soak" --drills "$RESULT/drills" --pubkey "$RESULT/lab.pub"
```

```sh
python3 -I scripts/run_resilience.py --profile daily --output "$RESULT" \
  --pg16 "$PG16_BIN" --pg17 "$PG17_BIN" --pg18 "$PG18_BIN"
python3 -I scripts/recovery_review.py \
  --store "$RESULT/soak" --drills "$RESULT/drills" --pubkey "$RESULT/lab.pub" > replay.json
cmp replay.json "$RESULT/review.json"
```

The runner generates an ephemeral test key. Keep the public key and signed inputs together, and authenticate that key separately when transferring the set. Local signatures cannot prove independent supervision or wall-clock time. The runner schedules drills after windows 1, 720 and 1,425. A drill uses fresh temporary clusters for one version at a time. The streaming pair never shares a data directory with the concurrent soak. Only a successful review produces review.json. On interruption, discard partial output and start again. Never concatenate partial runs.

## Workload and timing

Each soak creates a checksummed cluster and a 100,000-row ledger. Four sessions update disjoint partitions. Each waits 100 ms after a confirmed update. This pacing bounds the offered load at about 40 writes per second per server. Every minute must contain a positive count from each session. The monotonic timer includes the final worker drain. The runner checks each returned value, then reconciles every row against the sum of acknowledged updates for its partition.

The runner records cumulative WAL, checkpoint and autovacuum statistics and one resident memory sample per minute for the runner and the postmaster. Neither RSS value measures all server processes. Latencies exclude pacing. Only counts and percentile summaries are retained, so the hourly summary uses the median and maximum of minute p95 values. Summing percentiles or treating them as a global p95 would give misleading results. The final counter delta includes the forced checkpoint. PostgreSQL statistics may lag actual work.

The server keeps fsync, full-page writes and synchronous commit enabled. Short checkpoint and vacuum intervals deliberately exercise maintenance. At the end, two immediate stops interrupt transactions. Each restart must show redo, preserve committed markers, exclude uncommitted changes and match all row counters. These are process-level faults on a shared virtual disk. Host power loss, storage-controller caches and physical media durability are outside the experiment.

## Backup and point-in-time recovery

Every drill operates on a separate checksummed cluster with 50,000 synthetic rows. A canonical, ordered stream of IDs, counters and padding is hashed independently of the marker table.

| Boundary | Visible markers | Counter sum | Required evidence |
| --- | --- | --- | --- |
| Initial copy | 1 | 0 | Both restored copies match the initial state |
| First change | 1, 2 | 5,000 | Both PITR targets match this state |
| Last acknowledged write on primary | 1, 2, 3 | 25,000 | Caught-up standby and promoted server match |
| First new write after promotion | 1, 2, 3, 4 | 25,001 | State survives a second startup |

The physical path uses pg_basebackup with streamed WAL and a SHA-256 manifest. pg_verifybackup must accept the original and reject a disposable copy with a truncated PG_VERSION. A fresh server then boots the clean copy. The logical path uses a custom-format pg_dump and a single-transaction pg_restore into an empty database. Physical readiness includes copying and startup. Logical restore excludes database creation. Both timings exclude the subsequent data comparison.

For PITR, the primary archives completed WAL segments locally. The test records a named restore point and a UTC timestamp after marker 2, commits marker 3, switches WAL and waits for archiving. Separate clones recover to the name and the timestamp. Each must promote to a new timeline, match the entire earlier state, exclude marker 3 and accept another write. A third clone with an empty archive must fail because the target is unreachable. Neither backups nor archived WAL are distributed with the repository.

## Replication and failover

A streaming standby rejects a write with SQLSTATE 25006. The test pauses replay, confirms receipt up to a fixed flushed LSN and samples the byte gap five times while the standby still exposes only marker 1. Catch-up timing begins before the resume command and ends at the first poll that observes replay at or beyond the fixed boundary. It includes client startup and polling. This induced byte lag differs from network latency.

After reconciliation the harness confirms the old primary has stopped before promoting the standby. The clock starts before the immediate shutdown and ends after the new primary commits marker 4. This includes a full data comparison, and excludes application routing and detection delays. The harness confirms timeline 1 changed to 2 and restarts the promoted server. This controlled transition cannot guarantee zero loss if an asynchronous primary dies before its WAL reaches a standby.

## Operational boundary

The harness initializes disposable databases and uses private credentials and loopback endpoints. It accepts no remote connection string. Run it on an isolated test host. Keep credentials, backup contents, WAL and raw logs outside the repository. An uncatchable interruption can leave scratch files or processes. Confirm ownership and stop only the affected test instances before removing their scratch directories. No automatic election, distributed fencing, client reconnect or remote object storage is exercised.

## Inspect an interrupted attempt

Run `python3 -I scripts/soak_progress.py diagnostics/interrupted` to reproduce the separate 160-minute progress report. For a new campaign, pass its output directory. Each input must contain one contiguous sequence starting at minute 1. A partial line, a missing or duplicated minute, a gap in per-client activity or a counter reset causes rejection. During a live append, wait for a full line before retrying.

Progress files contain unsigned observations from the runner. The three files from the interrupted attempt stopped before the final reconciliation, so their reported updates cannot establish durability. The last WAL counter includes setup activity. No part of this attempt contributes to the signed daily review. Even 1,440 progress records cannot substitute for a completed receipt.

## Promotion timing investigation

In a separate ten-minute canary, two of three PostgreSQL 17.12 promotions took more than five seconds. The intervening primary stop took under 30 ms in both cases. The following diagnostic varies the standby WAL retrieval retry interval. It leaves the daily campaign settings unchanged.

Each pair uses two new primary and standby clusters. The probe checks the effective interval, confirms the committed row reached the replica, stops the old primary, promotes the replica and commits a second row. It verifies both markers and timeline 2. The first pair runs 5,000 ms then 250 ms. Each later pair reverses the previous order. The table shows the promotion portion only, including the promotion command and the first poll confirming recovery ended.

| PostgreSQL | Retry ms | Trials | Median ms | Maximum ms | Above 1 s |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 5,000 | 6 | 120.294 | 223.107 | 0 |
| 16.16 | 250 | 6 | 122.559 | 127.741 | 0 |
| 17.12 | 5,000 | 6 | 123.350 | 5,140.554 | 1 |
| 17.12 | 250 | 6 | 123.309 | 145.904 | 0 |
| 18.7 | 5,000 | 6 | 124.018 | 127.890 | 0 |
| 18.7 | 250 | 6 | 127.342 | 145.541 | 0 |

All 36 trials preserved the two markers. The long pause appeared once in the 5,000 ms group and never in the 250 ms group. Six observations per configuration are insufficient to identify the cause or justify a production configuration change. The probe uses a tiny marker table and no deliberately stalled replay. Its total time cannot be compared directly with a drill that also hashes 50,000 rows.

Replay all signed observations with `python3 -I scripts/promotion_review.py` and compare with `docs/promotion-200.json`. For a fresh test, put one major's binaries on PATH and use a private mode 0700 directory. Repeat with matching binaries for the other majors.

```sh
python3 -I scripts/promotion_probe.py --pg 17 --pairs 6 --scratch "$PRIVATE_DISK" > trial.json
```

The server setting is documented under wal_retrieve_retry_interval in the PostgreSQL 17 replication reference at https://www.postgresql.org/docs/17/runtime-config-replication.html.

## Reconcile a real host interruption

The second interrupted campaign left three stopped data directories on persistent storage. Each contained 83 complete progress windows. A fresh process copied each lab directory into a private sandbox. Each copy started in PostgreSQL single-user mode with an unclean control state. WAL redo began and ended. The copied clusters stopped cleanly, then pg_checksums scanned the data blocks.

The offline reader independently inverts the writer's stride of 7,919 across 25,000 keys per client. It regenerates the expected values for every ordered row using the recovered client totals and compares the SHA-256 digest. Each recovered client total must be at least as high as its last complete observation. The marker table must still be empty because the planned end-of-run crash sequence never started.

| PostgreSQL | Last reported | Recovered | Additional updates | Blocks checked | Bad checksums |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 195,609 | 196,861 | 1,252 | 6,877 | 0 |
| 17.12 | 195,620 | 196,878 | 1,258 | 6,875 | 0 |
| 18.7 | 195,596 | 196,844 | 1,248 | 6,934 | 0 |

Run `python3 -I scripts/incident_review.py` to verify signed receipts, the matching progress streams and the three early drills. Compare the output with `docs/incident-200.json`. The extra writes occurred after the final complete minute. The record cannot tell how many had an observed client acknowledgement. This experiment checks whether the recovered ledger contains the observed prefix. It cannot prove that every unobserved operation survived.

For a new interrupted lab, use `scripts/offline_recovery.py` only on a trusted, stopped PgChangeProof fixture with all data files on local storage. Never supply a running server, an untrusted cluster or production data. PostgreSQL loads configuration from the copied data directory. The helper removes the stale PID file only on the temporary copy. Select the same PostgreSQL binary version used by the runner, including pg_controldata and pg_checksums.

```sh
python3 -I scripts/offline_recovery.py --pg 17 --progress "$RESULT/progress-17.jsonl" \
  --stopped-lab-copy "$STOPPED_DATA" --scratch "$PRIVATE_DISK"
```

## Operate a 24-hour runner

A full day needs a host that will stay awake and connected to its local storage for the entire campaign. Use a dedicated, unprivileged Linux account. The CLI and tools must reside on trusted, executable paths. The preflight rejects mismatched patch versions within each tool set, missing programs, an existing destination or less than 1 GiB available at start. Allow several GiB for normal operations. A successful preflight cannot reserve resources or guarantee host uptime.

```sh
python3 -I scripts/run_resilience.py --profile daily --check-only --output "$RESULT" \
  --pg16 "$PG16_BIN" --pg17 "$PG17_BIN" --pg18 "$PG18_BIN"
```

For operation independent of an interactive shell, the optional Linux service template is in ops/pgchangeproof-soak@.service. Install a verified copy of the repository with its Linux executable under /opt/pgchangeproof. Use a dedicated pgchangeproof account and group. Check the executable paths and choose a new simple instance name on every run. The service manager creates a private state directory under /var/lib/pgchangeproof. The service has a private loopback network and a 25-hour limit. It never resumes partial data or automatically restarts a failed experiment.

```sh
systemd-analyze verify ops/pgchangeproof-soak@.service
sudo install -m 0644 ops/pgchangeproof-soak@.service /etc/systemd/system/
sudo systemctl daemon-reload
INSTANCE=trial01
sudo systemctl start "pgchangeproof-soak@${INSTANCE}.service"
systemctl status "pgchangeproof-soak@${INSTANCE}.service"
```

The runner atomically updates status.json with elapsed seconds, completed minutes per major, signed drill count and the lab public key fingerprint. It stops on a worker failure, a sustained progress stall, clock evidence of host suspension of at least one second, a wall clock jump of more than five seconds or excessive progress divergence. The status file is diagnostic. A stale running status after a restart cannot authorize release. On normal cancellation the runner stops child processes and discards the temporary signing key. A host crash can leave database copies on disk. Never distribute the raw output directory.

## Transfer a completed run

Record the SHA-256 digest of lab.pub on the trusted worker when it starts. Authenticate the digest through an independent channel. After the run finishes, set LAB_KEY_SHA256 to that digest. The export command checks the selected profile and signatures, recomputes the full review and allows only the public key, the signed evidence and the matching review into the archive. Keep the destination outside the run tree. No status files, progress logs, WAL or private material belong in this archive.

```sh
python3 -I scripts/campaign_export.py --run "$RESULT" --key-sha256 "$LAB_KEY_SHA256" \
  --out daily-evidence.zip
```

The default profile is daily. The smoke and canary profiles require an explicit selection. A full daily export has 512 files. Retain the entire verified directory for both signing stations as described in [Release readiness](READINESS.md). In a separate working copy, extract the verified export to daily-240 and copy lab.pub to keys/daily-2.4.0.pub. Authenticate the key before using it. Regenerate docs/recovery-240.json from the default review and run preflight again. A positive lab result is independent of Docker merge admission.
