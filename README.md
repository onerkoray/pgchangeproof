# PgChangeProof 2.4.0 · Preview 2

[Interactive demo](https://pgchangeproof.korayoner.dev/#demo) · [Dashboard](https://pgchangeproof.korayoner.dev/#dashboard) · [Documentation](https://pgchangeproof.korayoner.dev/#docs) · [Preview downloads](https://github.com/onerkoray/pgchangeproof/releases/tag/v2.4.0-preview.2) · [Open source directory](https://oss.korayoner.dev/#pgchangeproof)

PgChangeProof rehearses PostgreSQL migrations on synthetic data before you merge them. It records which statements committed, checks your data contracts, measures reader waits and writes portable evidence for review. The merge workflow requires PostgreSQL 16, 17 and 18 to pass independently.

**Public preview for evaluation only.** The 24-hour lab campaign passed. This build has no production signature. The included public keys identify lab evidence only. See the [lab validation report](docs/VALIDATION-2.4.0.md) for the original scope and limitations.

### Hosted checks after publication

[PR #1](https://github.com/onerkoray/pgchangeproof/pull/1) passed [three PostgreSQL rehearsals and the merge gate](https://github.com/onerkoray/pgchangeproof/actions/runs/52802059757). The [Windows MSVC](https://github.com/onerkoray/pgchangeproof/actions/runs/52802063602/job/163441789535) and [Linux GNU](https://github.com/onerkoray/pgchangeproof/actions/runs/52802063602/job/163441789086) jobs built, tested and packaged the corrected CLI on native runners. These checks cover the post-preview commit. The original Preview 2 downloads retain the lab build.

See the [native build history](https://github.com/onerkoray/pgchangeproof/actions/workflows/release.yml) for Apple Silicon and subsequent runs. The merge queue trial, independent-host failover and production signing remain open.

## Start here

| Goal | Read |
| --- | --- |
| Follow one migration from failure to approval | [First migration](docs/START.md) |
| Add the gate to pull requests and a merge queue | [GitHub Actions](docs/CI.md) |
| Check platforms, upgrades and removal | [Support matrix](docs/SUPPORT.md) |
| Prepare or audit a release | [Release readiness](docs/READINESS.md) and [release signing](docs/RELEASE.md) |
| React to a compromised key or package | [Incident response](docs/INCIDENT.md) |

Open `PgChangeProof-2.4.0.html` from the extracted full package to use the demo, dashboard and documentation without a server. The dashboard contains 323 evidence records.

The 24-hour test recorded 10,256,444 updates with zero unreconciled rows on a shared host. WAL per update on PostgreSQL 18 rose to 1.33 times the second-hour value against a limit of 1.50. The cause remains open.

## Verify the package

Use the named `preview2` ZIP assets for the signed lab inventories. The source ZIP requires a separate verifier. The full ZIP contains the lab executables. GitHub's automatic source downloads contain the public checkout with updated links, site files and CI settings. The original ZIPs retain their pre-publication labels.

Compare the ZIP digest with a copy that you received through another channel. Then use a trusted verifier in a fresh extraction. The bundled verifier and key only detect accidental changes.

```sh
bin/pgchangeproof verify-sums --strict --sums SHA256SUMS --sig SHA256SUMS.sig --pubkey keys/release-2.4.0.pub
```

On Windows, use `bin\pgchangeproof.exe` for offline commands. Live Docker rehearsals require Linux x86-64 with cgroup v2.

## Review a migration decision

The recorded example makes a column required. With the backfill first, both steps commit on all three versions. With the constraint first, each version stops with SQLSTATE 23502 and commits nothing.

```sh
dir=qualification-recordings/docker18/accepted
bin/pgchangeproof inspect --bundle "$dir/evidence.pcpe" \
  --sha256 "$(cat "$dir/manifest.sha256")" --sig "$dir/evidence.sig" \
  --pubkey keys/evidence-2.4.0.json
```

Use `advice.py` to get recommendations for a rejected change.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
d=qualification-recordings/docker18/rejected
python3 -I scripts/advice.py --record "$d" --sha256 "$(cat "$d/manifest.sha256")" --pubkey keys/evidence-2.4.0.json
```

## Explore the experiments

These experiments describe how the tool and PostgreSQL behave in a lab. None of them can approve a migration.

| Question | Protocol | Result |
| --- | --- | --- |
| Do acknowledged writes survive compound faults? | [Compound failover](docs/FAILOVER.md) | [2.4.0](docs/VALIDATION-2.4.0.md) |
| Does a paced workload stay stable for a full day? | [Replication and recovery](docs/RECOVERY.md) | [2.4.0](docs/VALIDATION-2.4.0.md) |
| What happens when synchronous standbys disappear? | [Release readiness](docs/READINESS.md) | [2.3.0](docs/VALIDATION-2.3.0.md) |
| How do two hosts behave during a network partition? | [Network partitions](docs/PARTITION.md) | [2.3.0](docs/VALIDATION-2.3.0.md) |
| Which promotion settings shorten a cutover? | [High availability](docs/HA.md) | [2.1.0](docs/VALIDATION-2.1.0.md) |
| How do WAL and checkpoints affect sustained writes? | [Durability and WAL](docs/ENDURANCE.md) | [1.9.0](docs/VALIDATION-1.9.0.md) |
| How do mixed reads and writes behave on large tables? | [Mixed workloads](docs/CONTENTION.md) | [1.8.0](docs/VALIDATION-1.8.0.md) |
| What does losing an index cost under concurrency? | [Concurrency lab](docs/STRESS.md) | [1.7.0](docs/VALIDATION-1.7.0.md) |

Replay the current evidence offline with a trusted verifier.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 -B scripts/matrix_240.py
python3 -B scripts/failover_review.py
python3 -B scripts/recovery_review.py --minutes 10 --rounds 3 \
  --store canary-240/soak --drills canary-240/drills --pubkey canary-240/lab.pub > review.json
cmp review.json docs/canary-240.json
```

## Related tools

Use [trueup](https://github.com/onerkoray/trueup) to compare rows across snapshots and [Config Replay](https://github.com/onerkoray/config-replay) to review database settings across upgrades.

## Build from source

Use the pinned Rust 1.89 toolchain with Clippy and rustfmt, and Python 3.11 or later. Start with a clean source tree in Bash. The first command remaps build paths before compilation so they stay out of packages.

```sh
source scripts/portable-env.sh
cargo fetch --locked
cargo build --release --locked
export PCP_BIN="$PWD/target/release/pgchangeproof"
python3 scripts/preflight.py --offline
python3 scripts/privacy.py .
```

Run preflight in a working copy. It refreshes reports under `docs/` and therefore changes the signed inventory. Use disposable environments and synthetic data for every live test. A native run cannot authorize a merge.

## Upgrade

Replace the pinned evidence and release public keys, then repeat the live rehearsals with the new executable. A gate that requires the current engine rejects earlier evidence. The previous Docker receipts are in `qualification-230`.

The workflows now need the Actions variable `TRUEUP_ARCHIVE_URL`. See the [CI guide](docs/CI.md). Both signing stations now require a daily campaign that committed to the limits in `ops/acceptance.json`. Campaigns recorded by 2.3.0 remain readable but cannot authorize a 2.4.0 release.

## Reference

- [CLI and exit codes](docs/CLI.md)
- [Migration behavior](docs/MIGRATIONS.md) and [workload model](docs/WORKLOAD.md)
- [Risk and drift analysis](docs/ANALYSIS.md) and [performance calibration](docs/CALIBRATION.md)
- [Evidence format](docs/EVIDENCE.md) and [security boundaries](docs/SECURITY.md)
- [Project history](docs/HISTORY.md), [offline application](docs/WEB.md) and [launch checklist](docs/OSS-LAUNCH.md)

PgChangeProof uses the Apache-2.0 license. Embedded font licenses are under `web/fonts/`.
