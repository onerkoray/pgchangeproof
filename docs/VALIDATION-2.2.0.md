# PgChangeProof 2.2.0 validation

**Engineering preview · 25 December 2026 · Release blocked**

The controller observed every acknowledged key after the isolated link recovered and after forced primary loss. It took 14.012 seconds to observe the first new client acknowledgement on PostgreSQL 16 despite a 0.755-second promotion. Test client deadlines and reconnection behavior separately before tuning the database. The records do not establish the cause of the full delay.

## Separate Linux guests

Each major used a fresh pair of Linux VMs with separate kernels, independent PostgreSQL processes and a private Ethernet link. All six guests ran on one physical host using software emulation. All guest data was memory-backed. The host disabled no real network interfaces. The VMs were destroyed after testing.

Times are seconds measured by the host. First acknowledgement and both writers done start at the same instant, immediately before the primary VM is terminated. The second endpoint requires all six writes on the new primary. These are observed values from one run per version under shared CPU load.

| PostgreSQL | Link offline | Catch-up | Promotion | First acknowledgement | Both writers done |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 13.152 | 0.870 | 0.755 | 14.012 | 14.663 |
| 17.12 | 13.714 | 1.852 | 2.326 | 5.321 | 14.035 |
| 18.7 | 14.818 | 4.124 | 0.961 | 4.444 | 15.064 |

While the NIC was down, the old writer committed 1,000 rows in a single transaction. The standby was behind and failed the eligibility check. After reconnecting, it caught up and was still ineligible while the original writer remained active. Only then did the controller enable synchronous remote apply and start two retrying writers.

| PostgreSQL | WAL gap (bytes) | Before | After | Retries | Final rows | Missing acknowledged keys | Duplicate keys |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | 154,864 | 4 | 6 | 2 | 1010 | 0 | 0 |
| 17.12 | 154,752 | 3 | 6 | 3 | 1009 | 0 | 0 |
| 18.7 | 157,792 | 4 | 6 | 3 | 1010 | 0 | 0 |

Before and after count client acknowledgements in addition to the 1,000-row batch. The controller saw an active transaction, killed the original VM, waited for its process to exit, checked the replay boundary and requested promotion. It verified the complete key ranges and values before and after restarting the promoted database. All three systems entered timeline 2. There were no missing acknowledged keys across 3,029 final rows. This does not prove zero data loss for a simultaneous partition and primary failure.

## Native 24-hour campaign

The daily run began at approximately 14:32 UTC on 25 December 2026. It requires four writers and 100,000 synthetic rows per major, 4,320 complete minute windows, nine independent recovery drills and six post-workload crash checks. The native processes use local persistent storage. They are separate from the diskless VM study.

The following fixed checkpoint covers the first ten full minutes per version. It binds 67,909 reported updates to the three raw streams and includes the first signed recovery drill for each server. It is a progress record. It cannot certify the final state of any database.

| PostgreSQL | Minutes | Reported updates | Slowest minute (updates) | Worst minute p95 (ms) |
| --- | --- | --- | --- | --- |
| 16.16 | 10 | 22,628 | 2192 | 29.843 |
| 17.12 | 10 | 22,645 | 2222 | 24.680 |
| 18.7 | 10 | 22,636 | 2194 | 30.304 |

The daily campaign has no completed signed set in this preview. The reviewer requires uninterrupted windows from one campaign, the final ledger, independent key authentication, all recovery drills and the signed set manifest. Time from the historical 2.0.0 canary and the 2.1.0 smoke is excluded. The separate HA observations below the VM section on the dashboard are historical.

## Validation boundaries

- Linux formatting, Clippy and 67 Rust tests passed. Eight VM and checkpoint controls, seven historical HA controls and 21 non-daily recovery tests passed. Invalid signatures, changed data, wrong-major files, inconsistent timelines, missing keys and a truncated stream were rejected.
- The initial minimal VM image lacked libpqwalreceiver. A connected standby was mandatory, so setup-only trials were discarded. The build helper now checks that dependency. The final signed records contain the three successfully reconciled experiments.
- The first Docker 16 attempt failed in the worker. The first Docker 17 backfill-first run was inconclusive because lock sampling had a 479,667 microsecond gap. A completed migration alone cannot clear that check. No policy limits were increased.
- The Windows x86-64 GNU target was cross-compiled and the Apple Silicon target was checked. Native Windows and macOS runs, GitHub-hosted execution and production signing were outside the experiment.
- The CycloneDX and SPDX inventories cover 147 components with no unresolved license entries. The public keys are lab identities. A bundled public key is insufficient to establish independent trust.

## Docker regression

The isolated retries for 16 and 17 and the completed 18 run produced six signed Docker Engine 28.5.2 receipts. All three backfill-first plans committed both steps. All three constraint-first plans rolled back with SQLSTATE 23502. The worker and its cleanup were verified for each recorded case. GNU and musl Linux binaries reproduced the same policy decisions. Earlier failed attempts are reported above.

The offline quality gate passed 43 of 45 checks. Only recovery_replay and recovery_controls remain blocked by missing full-day evidence. A preview requires exactly this blocked set. The normal site build rejects it. Ten local act dispatch, PR and merge queue scenarios produced the expected decisions. These workflows use signed lab recordings and a local artifact service.

## Verify the files

Run the first command beside the downloaded artifacts. Run the second in a fresh extraction with a trusted verifier. Generating new files in the extraction before strict inventory verification can invalidate that check.

```sh
sha256sum --check PgChangeProof-2.2.0-SHA256SUMS.txt
pgchangeproof verify-sums --strict --sums SHA256SUMS --sig SHA256SUMS.sig --pubkey keys/release-2.2.0.pub
```

- Release public key SHA-256 — `ae67ca628856e70e64dfd142395cb660a2f6d60d7488e7f842dca25f26f4a093`
- Evidence keyring SHA-256 — `4182f865cc30359692b57d720868af576359f72834085f41632e0b1676ec67c5`
- GNU Linux CLI SHA-256 — `24b399b8c6972aff7a165c4f93ea41dc59df6ad4330717588bd7a9b6673e737b`

The signed VM observations are under partition-recordings. The checkpoint and three signed recovery drills are in diagnostics/early-220. Inspect docs/partition-220.json, docs/checkpoint-220.json and docs/v1-preflight.json for the corresponding reviews. The VM test does not authorize any migration or release.
