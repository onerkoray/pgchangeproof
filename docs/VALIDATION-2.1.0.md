# PgChangeProof 2.1.0 validation

**Unpublished engineering preview · 25 December 2026**

Keep the control profile. The alternative reduced median replica catch-up on all three versions, but recovered the writer sooner in only 11 of 24 matched comparisons. Its longest PostgreSQL 18 interruption increased to 406.34 ms. These results support further testing of the two settings separately.

## Writer availability

The lab ran 24 fresh primary and standby topologies. Each experienced one interrupted replication stream and two writer cutovers. All 48 first writes succeeded within one second of requesting shutdown. The median and longest columns measure this interval. Other columns show component medians in milliseconds. Catch-up and rebuild are separate operations.

| PostgreSQL | Profile | Median | Longest | Promote | Route and write | Catch-up | Rebuild |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 16.16 | control | 256.27 | 386.06 | 146.86 | 31.77 | 212.34 | 1302.16 |
| 16.16 | fast | 272.80 | 311.31 | 161.43 | 27.38 | 182.95 | 1306.76 |
| 17.12 | control | 218.16 | 319.45 | 127.55 | 26.46 | 178.37 | 1107.00 |
| 17.12 | fast | 221.43 | 274.43 | 125.82 | 26.16 | 166.06 | 1165.34 |
| 18.7 | control | 287.45 | 367.79 | 182.54 | 29.04 | 160.60 | 1284.77 |
| 18.7 | fast | 281.62 | 406.34 | 175.99 | 29.15 | 130.40 | 1251.97 |

Each row includes eight writer cutovers and four standby rebuilds. Each comparison matches direction and trial pair. Negative differences favor the alternative. Relative changes compare profile medians.

| PostgreSQL | Fast wins | Paired median Δ (ms) | Writer median change | Catch-up change |
| --- | --- | --- | --- | --- |
| 16.16 | 3/8 | 15.77 | +6.5% | -13.8% |
| 17.12 | 4/8 | -3.55 | +1.5% | -6.9% |
| 18.7 | 4/8 | 8.08 | -2.0% | -18.8% |

All 24 disconnects left the source writable for a transaction containing 5,000 new rows. The CLI rejected the stale standby, then continued to reject it after replay until the old source stopped. Both switches verified the required WAL position, standby read-only behavior, rollback of the interrupted transaction and suppression of a duplicate retry. All 24 fresh replacements passed restart and ledger checks. Each final ledger held the expected 5,003 rows. Temporary database directories were removed.

**Scope.** These native Linux experiments used synthetic data and loopback connections on one shared host, with other validation work running concurrently. Failure detection, DNS, client retry backoff and independent host fencing are outside the measured interval. The replication interruption used a configuration reload. The writer was stopped after replay of the known committed boundary. No cross-host partition, independent quorum service or uncontrolled loss of the primary was tested. No production RTO, RPO or availability guarantee follows from these observations.

## Recovery regression

An independent one-minute 2.1.0 smoke campaign ran four paced writers per version and one recovery drill each. Times are milliseconds. Each drill checked backups, physical startup, a logical restore and recovery to both a named point and a timestamp. The damaged backup and missing WAL controls were rejected. Offline verification reproduced the signed set's review.

| PostgreSQL | Updates | Base backup | Logical restore | Named PITR | Timestamp PITR |
| --- | --- | --- | --- | --- | --- |
| 16.16 | 2328 | 1692.57 | 123.04 | 1097.61 | 1224.63 |
| 17.12 | 2328 | 659.91 | 98.18 | 1018.19 | 1027.15 |
| 18.7 | 2328 | 746.29 | 169.69 | 1570.22 | 1599.47 |

The ten-minute canary shown below the HA comparison is a separate historical 2.0.0 run. Neither short campaign qualifies a day.

## Engineering checks

- The Rust workspace passed 67 tests on Linux. Formatting and Clippy passed. The HA suite covers seven test groups, including altered evidence, key separation and malformed input.
- Docker Engine 28.5.2 ran the current binary in a Linux virtual machine. All three backfill-first migrations committed both steps. All three constraint-first attempts rolled back with SQLSTATE 23502. All six signed receipts passed independent audit and cleanup checks.
- Linux x86-64 GNU and musl produced identical policy matrices. The Windows x86-64 GNU build was cross-compiled. Apple Silicon received a cross-target workspace check. No native Windows or macOS run is claimed.
- The local act runner checked ten PR, merge queue and dispatch cases and two release cases. The release test qualified matching plans and rejected a foreign PostgreSQL 18 plan. The tests used recorded Docker inputs and local artifact services. See docs/actions-210.txt and docs/release-actions-210.txt.
- The test distribution uses separate lab identities for evidence and inventory signing. The generated CycloneDX and SPDX inventories cover 147 components with no unresolved license entries. Production signing, hosted workflows and public deployment remain outside this run.

## Release decision

The offline preflight passed 40 of 42 checks. Only recovery_replay and recovery_controls remain blocked. Both require a complete 24-hour campaign. The default gate remains blocked. Do not concatenate interrupted runs. Require 1,440 consecutive minute records per version, six crash checks, nine recovery drills, a separately authenticated daily key and a successful unrestricted preflight before considering release.

## Verify the delivery

The following SHA-256 fingerprints identify this lab snapshot. Obtain trust independently for any production use. The outer checksum list covers all five delivered artifacts. Both repository ZIPs contain signed internal inventories.

- Release public key file — `717d911fed32682d5a50c4dbbf5863e04be7a41eb1ad810692b765aafbf8535c`
- Evidence keyring file — `c636abb1f1719b4d8fd6c45cfd5b14dadf591fbaca420f25145ea99eba8c9f04`
- Linux GNU verifier — `da3254ff533f2de15ede8757bc3abe72fb4fe1ed98738115d87e46aa2be43ea7`

Run the first command beside the downloaded files. Run the second inside a fresh extraction with a trusted verifier on PATH, before generating additional files.

```sh
sha256sum --check PgChangeProof-2.1.0-SHA256SUMS.txt
pgchangeproof verify-sums --strict --sums SHA256SUMS --sig SHA256SUMS.sig --pubkey keys/release-2.1.0.pub
```

The signed native recordings are in ha-recordings. Read docs/ha-210.json for the derived statistics, docs/matrix-210.jsonl for the Docker outcomes and docs/v1-preflight.json for the gate inventory. The full snapshot includes the offline application. Open Dashboard → Recovery and select a PostgreSQL version to compare profiles and export the derived JSON.
