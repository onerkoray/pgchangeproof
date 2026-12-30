# PgChangeProof 2.0.0 preview 2 validation

**Daily qualification remains blocked.** The completed ten-minute lab contains three independent workloads and nine recovery drills. Two interrupted campaigns have separate diagnostic records. No partial interval counts toward a full day.

## Signed canary

Each PostgreSQL server held 100,000 rows. Four writers paused 100 ms after each acknowledgement. Every counter matched after the workload and after each of two forced interruptions. PostgreSQL replayed WAL on both restarts. The committed markers survived and pending transactions remained invisible.

| PostgreSQL | Duration s | Updates | Slowest minute | Worst minute p95 ms | WAL MiB | Restart 1 ms | Restart 2 ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 600.104 | 23,562 | 2339 | 9.523 | 93.86 | 211.071 | 229.814 |
| 17.12 | 600.103 | 23,567 | 2339 | 8.938 | 91.22 | 316.582 | 212.802 |
| 18.7 | 600.106 | 23,562 | 2334 | 9.017 | 92.4 | 213.359 | 217.794 |

## Replication, promotion and recovery

Each drill used a fresh local primary and standby. Replay paused while WAL transmission continued. The measured byte gap remained positive in all five observations per drill. Replay reached the target before fencing. The former standby switched from timeline 1 to 2, accepted a new write and retained it on restart.

All times below are milliseconds. Catch-up includes polling. Failover runs from the immediate stop request through the first committed change on the promoted standby and includes full row reconciliation. Physical startup and PITR include the copy. Logical restore excludes database creation.

| PostgreSQL | Round | Gap bytes | Catch-up | Failover | Base backup | Physical startup | Logical restore | Named PITR | UTC PITR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 1 | 6,272,792 | 113.957 | 431.778 | 629.416 | 472.198 | 197.134 | 704.429 | 958.747 |
| 16.16 | 2 | 6,272,792 | 103.306 | 296.644 | 715.418 | 496.832 | 89.647 | 979.44 | 977.484 |
| 16.16 | 3 | 6,246,888 | 116.832 | 282.457 | 475.943 | 465.208 | 84.015 | 1024.027 | 984.341 |
| 17.12 | 1 | 6,255,480 | 108.897 | 5338.194 | 943.218 | 741.22 | 113.621 | 1197.82 | 661.912 |
| 17.12 | 2 | 6,271,864 | 109.593 | 5431.363 | 522.792 | 480.649 | 119.632 | 939.465 | 872.756 |
| 17.12 | 3 | 6,246,888 | 110.201 | 302.954 | 534.67 | 472.903 | 70.39 | 859.51 | 889.573 |
| 18.7 | 1 | 6,246,912 | 117.766 | 297.837 | 608.13 | 680.038 | 157.429 | 945.843 | 1027.061 |
| 18.7 | 2 | 6,266,960 | 117.235 | 290.001 | 557.067 | 699.288 | 194.056 | 980.929 | 744.771 |
| 18.7 | 3 | 6,246,912 | 120.553 | 313.246 | 492.707 | 579.422 | 71.616 | 849.518 | 799.36 |

All nine physical and nine logical restores matched the initial 50,000 rows. Both PITR modes in all nine drills retained markers 1 and 2, excluded marker 3, matched the expected digest and accepted a new write. Each damaged backup and each missing-archive control was rejected. The standby rejected writes before promotion with SQLSTATE 25006.

## Interrupted attempt

The first attempt stopped after 160 complete one-minute windows per version. The runner reported 1,130,542 updates across the three servers. This is an observation count. Final ledger reconciliation, post-load crash checks and signed daily receipts are absent. Each new daily qualification starts at minute 1.

## Host interruption and standalone recovery

The second interrupted attempt left 83 full minutes per major. WAL redo completed on private copies of the stopped data directories. The recovered state included the entire recorded prefix and 3,758 additional updates after the last full sample. All 300,000 synthetic row counters matched. Page verification found no checksum errors in 20,686 blocks. The additional updates have no final client acknowledgement log.

| PostgreSQL | Last complete window total | Recovered | Additional | Blocks checked |
| --- | --- | --- | --- | --- |
| 16.16 | 195,609 | 196,861 | 1,252 | 6,877 |
| 17.12 | 195,620 | 196,878 | 1,258 | 6,875 |
| 18.7 | 195,596 | 196,844 | 1,248 | 6,934 |

The host copies and their secrets are excluded. Signed receipts tie each row digest to its progress file. The offline review reconstructs the expected digest from the key permutation and the four recovered counts.

## Promotion timing

Two of three canary promotions on PostgreSQL 17.12 exceeded five seconds. A follow-up experiment used 36 fresh pairs of database instances across all three majors. Each trial confirmed the original and new write. One PostgreSQL 17.12 promotion took 5.141 seconds. The other 35 took less than 250 ms. The small sample cannot establish a cause or support a configuration change.

## Durable runner

The new supervisor passed a live three-major smoke test. It also handled cancellation with all three servers running and refused to reuse the cancelled directory. A signed smoke export contained exactly 16 allowed files. The service template passed systemd-analyze verify. This sandbox starts processes directly and did not start a service through systemd. A host that stays up continuously is still required.

## Repeat the offline checks

Run the following commands in a working copy after checking the signed inventory. The default daily review is expected to return exit 3 for this preview.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -I scripts/recovery_review.py --minutes 10 --rounds 3 --store canary/soak --drills canary/drills --pubkey canary/lab.pub > review.json
cmp review.json docs/canary-200.json
python3 -I scripts/soak_progress.py diagnostics/interrupted
python3 scripts/incident_review.py > incident.json
cmp incident.json docs/incident-200.json
python3 -I scripts/promotion_review.py > promotions.json
cmp promotions.json docs/promotion-200.json
python3 scripts/test_recovery.py Controls Progress Promotion Incident Campaign
python3 scripts/matrix_200.py
```

The canary key ID is `c6c43d10108e1872`. Its ordered manifest has SHA-256 `d4f89ebb1655a2c159d9b762c366535a0fc74afc1a99df9de78e6747434bdad8`. The inventory key is separate. Authenticate the keys independently before trusting an archive.

## Release status

The offline gate passed 37 of 39 checks, including 65 Rust tests, formatting, Clippy, 88 historical compatibility checks and the migration matrix. Two daily checks remain blocked. The archive also contains 21 successful targeted recovery, interruption, export and progress tests. The production workflow still requires signed daily inputs.

Six Docker rehearsals covered both migration orders across all three majors. Filling missing data first passed. Constraint-first failed with SQLSTATE 23502 without committing a step. Ten migration and two release scenarios ran under local act. The project remains unpublished. Production signing and hosted runners were outside the test.

These are single-host tests on a shared virtual disk. The standby was caught up before shutdown. The observations cannot predict data loss during a network partition or end-to-end recovery time in production. See the [recovery guide](RECOVERY.md) for test boundaries and fresh campaign instructions.
