# Validation report · PgChangeProof 1.2.0

24 December 2026 · Linux x86-64 · Unpublished laboratory candidate

## Decision

Ready for a controlled pilot with synthetic or approved de-identified fixtures. Keep the risk threshold advisory until reviewers have calibrated the policy on their migrations. Production promotion remains pending. The [analysis contract](ANALYSIS.md) describes the exact scope of each check.

## Database experiments

PostgreSQL 16.16, 17.12 and 18.7 were each exercised with ten native scenarios and three Docker scenarios. The 39 retained trials include intentionally failing migrations and policies. All produced the expected classification. The [decision matrix](matrix-120.jsonl) has one row per scenario and runtime with three version reports in each row. Under `analysis-recordings/`, each trial includes the evidence, manifest pin and detached lab signature.

| Scenario | Runtime | Risk on each major | Recovery state | Observation |
|---|---|---:|---|---|
| neutral | Native | 0 | verified | Reviewed target matched |
| additive | Both | 35 | verified | Protected row projection changed, original veto retained |
| index_loss | Both | 65 | verified | Index removed and recreated |
| drift | Native | 85 | verified | Extra index violated the expected digest on every major |
| residual | Native | 85 | failed | Inverse left an unexpected object |
| inverse_error | Native | 85 | failed | Inverse returned SQLSTATE 42703 |
| data_loss | Native | 80 | failed | Catalog matched but protected data did not |
| untested | Native | 10 | not_tested | No inverse provided |
| rollback | Native | 75 | transaction_restored | Forward SQLSTATE 23502, no committed prefix |
| partial | Native | 100 | partial_commit | Forward SQLSTATE 23502 after a committed prefix |
| staged | Docker | 25 | not_tested | CI input passed the example review ceiling, explicit inverse requirement blocked it |

### Index regression

The primary lookup switched from Index Scan to Seq Scan on all three majors. Cost estimates rose from 8.30 to 37.00 planner units, roughly 4.46 times the original estimate. These numbers do not measure elapsed time. The score sums 5 for schema change, 15 for removal, 30 for lost indexed access and 15 for doubled cost. Recreating the index restored the scoped catalog, contracts, protected rows and original plan shape. With a ceiling of 64 the three-way Docker gate returned 1. A ceiling of 65 with schema agreement and verified rollback returned 0. Native diagnostics cannot grant admission.

### Sampling and repeat trials

Docker Engine 28.5.2 ran under Linux with cgroup v2 in QEMU guests. The CLI digest was checked against the preflight build. The guest harness checked for remaining containers after each retained trial. The comparison tool was trueup 0.8.2. These are small synthetic trials on emulated infrastructure. Do not use the latency values to rank releases.

The first staged runs on PostgreSQL 16 and 17 were inconclusive. The observed maximum gaps of 368,266 and 376,943 microseconds exceeded the 250,000 microsecond limit while other builds were running. Both were repeated under lower load with unchanged policy and passed. Only the final trials are in the signed set. In production, retain inconclusive attempts and investigate scheduling noise before accepting a repeat.

## Verification coverage

- [Local preflight](v1-preflight.json) passed 20 of 20 steps, including formatting, Clippy, [54 Rust tests](v1-rust-tests.txt), earlier evidence compatibility, release checks and [seven analysis controls](analysis-controls.txt). The workflow audit covered four files. The dependency inventory contains 147 components.
- GNU and musl Linux executables returned byte-identical reports for the signed matrix. The Windows x86-64 GNU executable was cross-compiled. The Apple Silicon target passed Cargo check for the workspace and all targets. Native Windows and macOS execution remains pending.
- [Six local Actions scenarios](actions-120.txt) exercised approval, performance failure, insufficient samples, risk denial, corrupt evidence and a missing artifact. The act harness substitutes checkout and live rehearsal with a local tree and recorded inputs. The pinned artifact actions ran locally. The actual Docker trials ran separately. Hosted runner permissions and branch protection remain untested.
- [Chromium tests](browser-120.txt) covered 390 and 1366 pixel layouts, all 13 analysis groups, risk changes, WebCrypto and offline operation. The catalogue includes historical evidence. Only 39 of 178 records belong to the new matrix.
- Separate temporary Ed25519 lab identities sign evidence and release inventories. Production identity, approval controls and public provenance remain outside the validation boundary. Use independent trusted keys for real admission.

## Path to production

Allow an estimated four to eight weeks of active work after this candidate, assuming representative pilot workloads and access to hosted runners and protected signing. This is a planning estimate. Promotion depends on evidence from the following checks.

1. Run the protected pull request, merge queue and release workflows on the intended hosts. Verify native installation and recovery on each supported operating system.
2. Exercise multiple representative applications with reviewed migrations, negative cases and realistic concurrency. Compare independent reviewer decisions with each score. Document false positives, missed regressions and sampling stability before adopting thresholds.
3. Rehearse recovery on disposable copies, including data checks beyond the public catalog, and agree on measurable time and data-loss objectives.
4. Verify independent production signing, key rotation, revocation, provenance and previous-version installation. Close release blockers and complete the [launch checklist](OSS-LAUNCH.md).

See the [historical 1.1.0 report](VALIDATION-1.1.0.md) for the prior matrix. Shared preflight and build logs in this snapshot refer to 1.2.0.
