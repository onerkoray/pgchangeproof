# Release readiness

## Decision

Read the current decision in the [validation report](VALIDATION-2.4.0.md). A short campaign only exercises the test machinery. Production approval requires a separate uninterrupted day on persistent storage, independently trusted provenance and distinct signing roles. Never combine shorter observations to reach a day.

## Reproduce the lab results

Use an independently trusted CLI and Python 3.11 or later. Run these commands in a working copy. A source build can set PCP_BIN to the absolute path of its release executable.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -IB scripts/quorum_review.py > quorum.json
cmp quorum.json docs/quorum-230.json
python3 -IB scripts/partition_review.py > partition.json
cmp partition.json docs/partition-230.json
python3 -IB scripts/test_quorum.py
python3 -IB scripts/test_partition.py
```

For a new quorum trial select one major at a time, place its matching PostgreSQL binaries first on PATH and create an empty private directory outside the repository. Use an unprivileged Linux account and disposable data.

```sh
mkdir -m 700 "$SCRATCH"
PATH="$PG16_BIN:$PATH" python3 -IB scripts/quorum_lab.py --pg 16 --scratch "$SCRATCH" > pg16.json
```

The harness sets up a checksummed primary and two SCRAM-authenticated physical standbys. With ANY 1 and remote_apply a successful commit requires one standby to replay the record. After the first standby stops, the other confirms a write. The second stop leaves a client waiting for synchronous replication. The test samples SyncRep twice at least two seconds apart before restarting one standby. A waiting client does not imply an aborted local transaction. Retry using a stable application key.

The stale replica must fail the replay boundary check. The caught-up replica remains ineligible until shutdown of the primary is confirmed. The controller promotes only the caught-up replica and checks the timeline, the duplicate retry and all 1,003 values after restart. This exercises synchronous commit and explicit fencing. A distributed leader election protocol and independent hardware failures remain outside this trial. For the separate two-guest experiment see [Network partitions](PARTITION.md).

## Run a daily qualification

1. Choose a dedicated Linux runner with externally retained storage. Verify the input checkout and candidate provenance in isolation. Use the exact reviewed GNU/Linux executable from the candidate archive. Record its SHA-256 digest before starting. Reserve several GiB on a local disk and prevent suspension.
2. Follow [Replication and recovery](RECOVERY.md) to check the host and launch a fresh daily profile. The supplied systemd unit runs one attempt per new instance. It starts three database workers, runs three recovery rounds per major and stops after the allotted time. A restart requires a new output directory.
3. During trusted startup, capture the SHA-256 of the campaign lab.pub file and retain the pin independently. Compare it with key_file_sha256 in status.json. A digest supplied only by the returned archive cannot establish identity. Review both the signer and the runner separately.
4. Keep an independent copy of each new journal head. The snapshot command below writes to a new directory on a separately mounted private volume. Run it from an external supervisor that can read the campaign. Choose a new destination for every checkpoint. The provided service does not send data over the network.

```sh
python3 -IB scripts/snapshot_journal.py --run "$RESULT" --planned 1440 \
  --key-sha256 "$DAILY_PIN" --out "$FIRST_COPY"
python3 -IB scripts/snapshot_journal.py --run "$RESULT" --planned 1440 \
  --key-sha256 "$DAILY_PIN" --previous-head "$LAST_HEAD" --out "$NEXT_COPY"
python3 -IB scripts/journal.py --run "$NEXT_COPY" --planned 1440 \
  --key-sha256 "$DAILY_PIN" --expected-head "$NEW_HEAD"
```

The first copy becomes available after 15 complete minutes on all three versions. LAST_HEAD is the previous successful head_sha256. NEW_HEAD identifies the new snapshot. Compare against independently retained values. The snapshot tool requires the previous head to be a strict ancestor. Without an expected head, an earlier valid prefix remains readable. Preserve the complete final campaign separately.

## Acceptance limits

The daily limits are in `ops/acceptance.json`. The runner copies that file before the workload starts, and the first signed interval contains its SHA-256 digest. A later change to a limit breaks the comparison.

| Group | Limits |
| --- | --- |
| Recovery point | No unreconciled row |
| Recovery time | Restart and failover drill within 60 s each |
| Load | At least 1,200 updates per minute, no statement above 30 s, hourly median p95 up to 100 ms |
| Resources | Runner growth up to 32 MiB, postmaster growth up to 16 MiB, table and WAL per update up to 1.5 times the second hour |
| Maintenance | At least 1,380 checkpoints and 144 autovacuum runs |

Check a completed campaign with the independently retained key digest. Exit status 0 means that every limit was met. Status 1 means that at least one was exceeded. Status 3 means that the evidence could not be verified.

```sh
python3 -B scripts/daily_assess.py --run "$RESULT" --key-sha256 "$DAILY_PIN" > assessment.json
```

## Integrity and interruptions

The journal stores one directory per common interval. It publishes a signed record after flushing each data block, the signature and the containing directory. Each record identifies the campaign key, expected length, previous signed record digest and cumulative stream digests. A smoke test uses one minute. The ten-minute profile uses two-minute intervals. The daily profile requires 96 consecutive intervals of 15 minutes. Partial progress is always diagnostic. A failed host can lose the most recent unarchived work. Local synchronization alone cannot survive deletion of the volume.

On interruption preserve the most recent authenticated prefix, investigate the cause and start a new campaign. The runner does not resume a broken timeline. Reject missing intervals, altered bytes, a substituted key or a mismatched head. A journal review alone always reports reconciled false. The separate full comparison checks every sample against its signed soak record before reporting matched_samples.

## Promotion requirements

Both stations also repeat the acceptance check against the reviewed `ops/acceptance.json`. The final binding signs the campaign key digest, candidate executable digest, journal head, duration and signed set digest. Both stations independently verify the campaign, compare the Linux candidate archive with its qualified digest, match the embedded executable to the binding and require a distinct campaign signer. On a non-Linux target provide the Linux archive from the same qualified attempt. Transfer the complete verified daily export to both stations. Follow [Release engineering](RELEASE.md) for the command lines.

A successful daily check covers 4,320 minute samples, six restart checks and nine recovery drills. It grants no merge permission. GitHub provenance verification, policy checks, independent reviewer approval and offline signing remain separate requirements. A signature authenticates statements from a trusted controller. It cannot independently prove elapsed time, physical isolation or the honesty of the runner. Protect that runner and its monitoring records.
