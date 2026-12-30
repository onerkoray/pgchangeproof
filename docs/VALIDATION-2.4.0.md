# PgChangeProof 2.4.0 validation

**Decision on 28 December 2026: development preview.** The 24-hour campaign completed and met every limit that was fixed before it started. The release candidate label waits for the open requirements below. No production release was signed or published. Hosted GitHub checks, independent machines and production keys are still open.

All measurements come from one shared Linux host without hardware virtualization. They describe this lab only.

## Status by requirement

| Requirement | Result | Evidence |
| --- | --- | --- |
| Migration gate on PostgreSQL 16, 17 and 18 | Passed | docs/matrix-240.jsonl |
| Compound failover with separate guests | Passed, 15 trials | docs/failover-240.json |
| Failover on independent machines | Not run | Needs at least three hosts |
| 24-hour campaign | Passed | docs/daily-240.json |
| GitHub Actions workflows | Passed locally, 12 cases | docs/actions-240.txt and docs/release-actions-240.txt |
| Hosted pull request and merge queue | Not run | Needs a GitHub repository |
| Release custody drill | Passed, 45 steps | docs/station-240.json |
| Production signature | Not issued | Needs keys held by the release owners |
| Native Windows and macOS | Not run | See [support matrix](SUPPORT.md) |

## Compound failover

| PostgreSQL | Trials | Acknowledged writes | Missing | Without quorum | Longest unplanned gap (s) | Longest planned gap (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 16.16 | 5 | 623 | 0 | 0 | 25.90 | 5.33 |
| 17.12 | 5 | 625 | 0 | 0 | 26.35 | 5.46 |
| 18.7 | 5 | 627 | 0 | 0 | 25.91 | 7.15 |

Each trial injected twelve faults into three database guests while two clients wrote. The clients retried 166 writes with an uncertain outcome. No key was duplicated. Every surviving database passed a full checksum scan and matched the client ledger after a restart. The gaps include deliberate observation periods and software CPU emulation. The limits were fixed before the first recorded trial. The rule that assigns a gap to one fault was refined after that trial. All trials pass under both rules. See [Compound failover](FAILOVER.md) for the sequence.

A guest power loss does not cover host power, a disk controller cache or a site failure. A fixed controller decides each promotion. Automatic leader election was not tested.

## 24-hour campaign

| PostgreSQL | Minutes | Updates | Slowest minute | Highest hourly median p95 (ms) | Longest statement (ms) | Unreconciled rows | Exceeded limits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 16.16 | 1,440 | 3,418,814 | 2,344 | 1.536 | 501.3 | 0 | None |
| 17.12 | 1,440 | 3,418,815 | 2,344 | 1.523 | 501.6 | 0 | None |
| 18.7 | 1,440 | 3,418,815 | 2,344 | 1.535 | 501.8 | 0 | None |

The three servers ran at the same time for one uninterrupted day. The review covers 4,320 one-minute samples, 96 signed intervals, six restart checks and nine recovery drills. Every new interval was copied to a second directory and verified against the previous copy while the test ran. Both directories were on the same host.

| PostgreSQL | WAL written (GiB) | Checkpoints | Autovacuum runs | Runner growth (KiB) | Postmaster growth (KiB) | Longest restart (s) | Longest failover drill (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16.16 | 7.94 | 1,439 | 2,337 | 5,832 | 0 | 0.05 | 0.22 |
| 17.12 | 8.05 | 1,439 | 2,221 | 5,804 | 0 | 0.05 | 0.22 |
| 18.7 | 8.30 | 1,439 | 2,092 | 5,816 | 0 | 0.07 | 0.22 |

The limits applied to the whole day without exceptions.

### WAL trend

| PostgreSQL | WAL per update, hour 2 (bytes) | WAL per update, hour 24 (bytes) | Ratio | Limit |
| --- | ---: | ---: | ---: | ---: |
| 16.16 | 2,320 | 2,696 | 1.16 | 1.50 |
| 17.12 | 2,299 | 2,731 | 1.19 | 1.50 |
| 18.7 | 2,327 | 3,101 | 1.33 | 1.50 |

This measurement came closest to its limit. WAL per update rose in steps, each time autovacuum became less frequent. Autovacuum fell from about 127 runs per hour to 69, 66 and 41 on PostgreSQL 16, 17 and 18. More full-page images were written between runs. The table size did not change. The interrupted first attempt reached about 37 autovacuum runs and 450 MB of WAL per hour within its first hours and stayed at that level until minute 780. The last hour on PostgreSQL 18 wrote about 440 MB. This suggests a plateau. The reason for the different autovacuum intervals was not identified. Watch this value in a longer run.

## Interrupted attempts

Two 24-hour attempts stopped when the lab host restarted. The cause of the restarts is unknown. Neither attempt counts toward qualification, and none of their samples were reused.

| Attempt | Minutes completed | Signed intervals verified | Slowest minute (updates) | Longest statement (s) |
| --- | ---: | ---: | ---: | ---: |
| 1 | 803 | 53 | 2,332 | 0.35 |
| 2 | 88 | 5 | 2,368 | 0.03 |

No load limit had been exceeded when either attempt stopped. Each later attempt started from zero with the same executable, scripts and limits.

## Ten-minute canary

| PostgreSQL | Updates | WAL (MiB) | Highest p95 (ms) | Recovery drills |
| --- | ---: | ---: | ---: | ---: |
| 16.16 | 23,717 | 69.6 | 1.290 | 3 |
| 17.12 | 23,717 | 70.4 | 1.323 | 3 |
| 18.7 | 23,717 | 71.5 | 1.366 | 3 |

The canary used the same executable and the same measurement limits before the daily campaign started. It cannot qualify a release.

## GitHub Actions and release custody

- The act harness ran ten pull request, merge queue and manual cases and two release handoffs. It used the real artifact actions with local storage. Every unsafe case was blocked.
- No workflow ran on GitHub. Repository permissions, required checks, queue behavior and OIDC attestations are unverified.
- The custody drill used separate accounts for producer, approver, signer and consumer. The signer had no network interface. Refusals, key rotation, revocation and rollback behaved as expected in all 45 steps.
- The drill used the production approval code with the completed campaign. GitHub provenance was simulated, and the Windows and macOS candidates were placeholders.
- All drill keys were disposable. They were destroyed at the end of the drill.

## Engineering checks

- The offline gate passed 53 of 53 checks.
- Two clean source trees produced the same Linux GNU executable. Its SHA-256 digest is `1873efa2a1d4110310759e9dfc2d1051023f12deb220fc604288952e3e22cbcd`. The canary, the daily campaign and the lab packages use these exact bytes.
- A signed 2.3.0 package was upgraded to 2.4.0, rolled back, upgraded again and removed on Linux. Altered packages and revoked signers were refused, and the installed version was kept.
- The musl executable gave the same matrix results as the GNU executable. The Windows GNU executable matched Linux in seven offline cases under Wine. Details are in docs/platform-240.txt.
- The 144 locked Rust packages have no open advisory in the RustSec database copy checked on 26 December 2026.

## Defects fixed in this version

- The lint command could miss or misread statements around comments, quoted text and dollar-quoted blocks.
- A paused virtual machine could resume without stopping a campaign when only its wall clock moved.
- The daily result had no limits that were fixed in advance. A complete but unhealthy day could have qualified.
- The privacy scanner did not open nested TAR archives or detect numeric GitHub account URLs.
- The download script contained an address tied to one GitHub account. It now uses a repository variable with a pinned digest.
- The curve25519-dalek version matched RUSTSEC-2026-0620. The affected code was not used on the pinned toolchain. The dependency is updated.

## Open before production

1. Repeat the failover sequence on at least three independent machines.
2. Open a real pull request and a merge queue entry in a staging repository and record the run IDs.
3. Create production keys on two separate stations and approve the hosted candidate. Keep private keys outside the repository.
4. Run the native Windows and macOS packages.
