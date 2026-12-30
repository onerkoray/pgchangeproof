# PgChangeProof 2.4.0 hosted review

30 December 2026 · Public preview 2 · Release candidate blocked

## Native execution

Both manual runs completed on GitHub-hosted machines. Each built the CLI, ran Rust tests and exercised packaging and installation with disposable test identities. A manual run has no release attestation or production signature.

| Source | Linux GNU x64 | Windows MSVC x64 | Apple Silicon |
| --- | --- | --- | --- |
| [c6d6e1e](https://github.com/onerkoray/pgchangeproof/actions/runs/52802063602) | Pass | Pass | [macOS 15 passed](https://github.com/onerkoray/pgchangeproof/actions/runs/52802063602/job/163441789515) |
| [5a9cbff](https://github.com/onerkoray/pgchangeproof/actions/runs/52802709513) | Pass | Pass | [macOS 26 passed](https://github.com/onerkoray/pgchangeproof/actions/runs/52802709513/job/163444074523) |

An earlier [Windows build](https://github.com/onerkoray/pgchangeproof/actions/runs/52801602160/job/163440234886) failed the strict enum size check. The initial macOS job was cancelled. [PR #1](https://github.com/onerkoray/pgchangeproof/pull/1) boxed the gate arguments and retained the warning policy. The named preview downloads predate that change.

The [digest inventory](hosted-240.json) records all six packages. Each outer digest was checked against the Actions artifact metadata. A separate review checked package contents, embedded executable format and architecture, installer files, SBOMs, checksums and privacy. Linux binaries matched across runs. Windows and macOS binaries differed across runs. Preserve each run and attempt as a separate set.

## Database evidence

The [pull request rehearsal](https://github.com/onerkoray/pgchangeproof/actions/runs/52802059757) passed on PostgreSQL 16.16, 17.12 and 18.7. Replaying its three archived deliveries with the reviewed policy produced the same decision JSON. This run used a pull request event. No merge group was exercised. Its artifacts cannot be combined with a separate native build to qualify a release.

## Check the binary before a signing handoff

The [original day](VALIDATION-2.4.0.md) passed its limits. Its signed executable digest differs from both hosted Linux builds. Replaying 4,320 samples from that archive cannot qualify a different executable.

| Linux GNU executable | SHA-256 |
| --- | --- |
| Original lab day | `1873efa2a1d4110310759e9dfc2d1051023f12deb220fc604288952e3e22cbcd` |
| Both hosted builds | `5f2e24f1f5bd5f8dbf04170780d07d95928536be6e63b6b1b8384af1b0306314` |

Use an independently trusted verifier, the inner Linux candidate ZIP from the Actions download and an independently authenticated digest for that ZIP. Obtain the campaign key digest at startup through a separate channel. The inventory fields `outer`, `package` and `binary` identify the transport ZIP, candidate ZIP and executable respectively. Keep the verified inputs immutable during review.

```sh
python3 -IB scripts/campaign_match.py \
  --candidate "$LINUX_CANDIDATE" --candidate-sha256 "$CANDIDATE_SHA256" \
  --run "$DAILY_RUN" --key-sha256 "$DAILY_PIN" --verifier "$TRUSTED_CLI"
```

The checker reads the candidate as data. It replays the signed day, validates the journal, binding, acceptance policy and recovery records, and compares executable hashes. Exit 0 means matching bytes and passing limits. Exit 1 means a mismatch or a breached limit. Exit 3 means that the inputs could not be verified. Every diagnostic report has `admission=false`. The production approval and signing checks still run independently.

## Open before promotion

1. Exercise a real merge group in an authorized organization repository. [GitHub limits merge queues to organization repositories](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue). Keep the current personal repository and its disabled ruleset unchanged until the checks are exercised.
2. Repeat the [15 failover trials](FAILOVER.md) across at least three independently powered, networked and stored hosts with real election, fencing and an external observer. Existing QEMU results remain single-host evidence.
3. Freeze the intended binary and run a [new uninterrupted day](READINESS.md) on persistent storage with independent checkpoints. Monitor the WAL trend. Verify the exact qualified Linux package against the new signed campaign.
4. Complete the [protected release workflow](RELEASE.md), including three database rehearsals and three packages from one attempt, verified provenance, independent approval and offline signing. Retain the private keys under separate custody.
