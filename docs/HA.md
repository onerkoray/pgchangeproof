# High availability and safe writer cutovers

Use this lab to decide whether a change improves client-visible recovery while preserving the last known committed state. The default control stays in place. No command here manages production infrastructure.

## Check a candidate

Pass a single UTF-8 JSON object to the local verifier. This synthetic example is one byte behind the required WAL position.

```sh
pgchangeproof ha-check --stdin <<'JSON'
{
  "schema": "pgchangeproof.ha-snapshot/1",
  "source_system_id": 42,
  "candidate_system_id": 42,
  "source_timeline": 1,
  "replay_timeline": 1,
  "required_lsn": "1/0",
  "replay_lsn": "0/FFFFFFFF",
  "source_fenced": true,
  "in_recovery": true,
  "replay_active": true
}
JSON
```

The exit code is 1. The output uses schema `pgchangeproof.ha-check/1` with eligible false, remaining_bytes 1, reasons containing only behind_fence, and admission false. Changing replay_lsn to 1/0 makes the candidate eligible and returns 0. Invalid input returns 3. Invocation errors such as omitting --stdin are argument errors.

The 4 KiB limit includes whitespace. Supply positive unsigned 64-bit system identifiers and positive unsigned 32-bit timelines as exact JSON integers. Preserve integer precision when using JavaScript. A log sequence number has two one-to-eight-digit hexadecimal parts separated by a slash. Both parts together must be nonzero. Duplicate, missing and unknown fields fail validation.

| Reason in output order | Required observation |
| --- | --- |
| source_not_fenced | The old writer has been positively prevented from accepting writes. |
| different_cluster | The two database system identifiers match. |
| different_timeline | Both observations refer to the same timeline. |
| not_standby | The candidate remains in recovery. |
| replay_paused | Replay is active. |
| behind_fence | The replay position covers the required flush position. |

The CLI returns all applicable reasons. Interpret remaining_bytes only when identity and timeline match. It is the nonnegative arithmetic difference between positions, independent of the other reasons.

**Trust boundary.** The caller supplies every observation. The check cannot authenticate freshness, prove timeline ancestry, exclude divergence or fence a host. An unreachable node is insufficient evidence of fencing. With unknown commit boundaries, conflicting signals or lost quorum, stop and escalate. Do not automate promotion from this result alone. No snapshot authorizes a merge.

## Reproduce the signed comparison

Use a trusted 2.4.0 Linux binary to replay the historical 2.1.0 recordings with Python 3.11 or later from the repository root. Independently authenticate the keys before using a downloaded snapshot. The verifier authenticates raw bytes before interpreting the content. It requires all three versions, a common signer, exact trial order, two timeline transitions and complete safety assertions. It rejects impossible timing totals and out-of-range values. The summary is derived from signed observations. It cannot independently observe the original processes.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -I scripts/ha_review.py > review.json
cmp review.json docs/ha-210.json
python3 -I scripts/test_ha.py
python3 -I scripts/recovery_review.py --minutes 1 --rounds 1 --store smoke-210/soak --drills smoke-210/drills --pubkey smoke-210/lab.pub > smoke.json
cmp smoke.json smoke-210/review.json
```

For a fresh run, use an unprivileged account on an isolated Linux worker. Set PG_BIN to one complete installation of the selected major. Keep scratch space local and private. Use a fresh output directory for each attempt.

```sh
umask 077
out=$(mktemp -d)
for pg in 16 17 18
do
  PG_BIN="/usr/lib/postgresql/$pg/bin"
  PATH="$PG_BIN:$PATH" python3 -I scripts/ha_lab.py --scratch "$out" --pg "$pg" --pairs 4 > "$out/pg$pg.json" || exit 1
done
```

Only complete output is usable. Do not reuse the packaged lab authority. Sign each new file with a separate lab key using `pgchangeproof sign --file FILE --key KEY --out FILE.sig`. To review a new set, call `ha_review.review(store=Path(directory), trust=Path(public_key), cli=Path(verifier))` from Python with scripts on the module path. Runs with other pair counts are exploratory. The signed comparison requires four pairs per major.

## Protocol

1. Initialize an isolated checksummed cluster with SCRAM, local synchronous commits, fsync and full-page writes. Create a streaming standby from a physical backup. Require SQLSTATE 25006 on a standby insert.
2. Clear the standby connection and observe the absence of both a streaming sender and a WAL receiver. Commit 5,000 rows on the source in one transaction. Check that the standby sees none. Reject the stale, unfenced candidate. Restore streaming, verify catch-up and reject the still unfenced candidate again.
3. Quiesce committed writes. Record the flushed WAL boundary and check replay and ledger contents. Leave an additional insert inside a sleeping transaction. Immediately stop the source and wait for process exit and client failure. Require a matching eligible standby before promotion.
4. Promote and observe recovery ending. Use a multi-host libpq connection with the stopped endpoint first and target_session_attrs=read-write. Require the first insert to reach the expected server. Retry the same primary key with ON CONFLICT DO NOTHING. Require an empty second result and exactly 5,001 committed rows.
5. Take a new physical backup from the promoted server. Rebuild at the original endpoint in a fresh data directory. Never start the old data directory as a writer. Verify streaming, commit row 5,002, then repeat the fenced switch in reverse. Check timeline 3, restart the final writer and verify exactly 5,003 unique IDs in range with amount equal to three times ID, including the aggregate sum. Confirm cleanup.

The control uses wal_retrieve_retry_interval of 5,000 ms and pg_ctl -w promote. The alternative uses 250 ms and pg_promote(false). Both paths poll recovery state and require a successful client write. The retry interval applies to WAL retrieval. It is neither a failover deadline nor a failure detector. The pair order alternates AB, BA, AB, BA. Each run creates new clusters. Both settings change together, so the experiment cannot isolate either effect.

## Reading the measurements

The primary endpoint starts immediately before requesting shutdown and ends after the first successful write command returns. It includes local fencing, readiness checks, promotion and reconnection. It excludes fault detection, preflight catch-up, retry verification, standby reconstruction and restart. Component timers omit checks between stages. Replica catch-up starts when restoring the connection and includes polling until streaming and row visibility. Rebuild includes a checkpoint, base backup, startup and standby checks.

Each profile has eight cutovers and four catch-up and rebuild observations per major. The paired delta is the median of fast minus control for the same pair and direction. It can differ from subtracting two independent medians. The one-second count is descriptive. Timings include client startup, local scheduling and shared storage contention. Trials share a host and directions within a trial are correlated.

For a production evaluation, repeat on separate failure domains with a quorum-aware controller, independent fencing, sustained write traffic, a real connection pool, asymmetric partitions, delayed acknowledgements and a predeclared recovery objective. Measure both data loss and end-to-end downtime from failure onset. Asynchronous replication can lose acknowledged writes. These observations cover a known committed boundary and a controlled stop. They provide no guarantee for abrupt host loss or a network partition.
