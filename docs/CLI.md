# CLI reference · `2.4.0`

Run from the extracted project directory. Offline verification, signing, policy replay, and gate commands have no dependency on a running database, Docker daemon, or `trueup` executable. Live Docker execution requires Linux x86-64 with Docker Engine and cgroup v2.

## Static SQL risk linter & multi-key trust store (`1.0.0`)

| Command and parameters | Effect |
|---|---|
| `lint --plan FILE [--strict]` | Validate plan structure and statically lint SQL steps for transaction-bound `CONCURRENTLY`/`VACUUM`, non-atomic autocommit prefixes, destructive DDL, exclusive-lock DDL, and insufficient planned samples. Never leaks raw SQL tokens. Exit `0` clean, `1` errors (or warnings under `--strict`), `2` invalid plan. |
| `keyring --out FILE --add PUB... [--revoke KEY_ID...]` | Assemble a canonical `pgchangeproof.keyring/1` multi-key Ed25519 trust store (1–32 keys, unique IDs, at least one active). All `--pubkey` flags on `verify`, `audit`, `inspect`, `gate`, `verify-file`, and `verify-sums` accept either a single `.pub` file or a keyring. |
| `verify-sums --sums FILE [--strict] [--root DIR] [--sig SIG --pubkey PUB_OR_KEYRING]` | Verify every entry of a strictly sorted LF `SHA256SUMS` manifest (rejecting symlinks, path traversal, duplicates, and CRLF) plus optional Ed25519 signature via Rust streaming SHA-256. Exit `0` valid, `3` invalid. |

In 1.0.1, --strict matches all regular files recursively against the signed list plus the supplied root sums and signature files. Empty directories are ignored. It rejects extra files and links. Verify in a fresh extraction, before running generators or Cargo. The default mode still verifies only the listed entries. A verified signature authenticates a key. Distribution identity requires an independently trusted public key.

## Evidence inspection (M6)

| Command and parameters | Effect |
|---|---|
| `inspect --bundle SOURCE [--sha256 PIN] [--sig SIG --pubkey PUB] [--policy FILE]` | Emit a sanitized `pgchangeproof.inspect/1` JSON summary with digests, signature status, latency p95 metrics, lock summary, SQL journal counts, and optional override policy simulation. Exit `0` for any authentic bundle, `2` invalid policy/input, `3` invalid/tampered bundle or signature. |

## Digital signing (M5)

| Command and parameters | Effect |
|---|---|
| `keygen --secret FILE --public FILE [--label NAME]` | Generate a new Ed25519 keypair (`pgchangeproof.secret-key/1` and `pgchangeproof.public-key/1`). Refuses to overwrite existing files. Secret file mode is `0o600` on Unix. |
| `sign --key FILE --bundle SOURCE --sha256 PIN --out SIG` | Validate an evidence bundle against its manifest pin, then emit a canonical domain-separated `evidence` signature envelope. |
| `sign --key FILE --file FILE --out SIG` | Compute SHA-256 of a regular non-symlink release artifact and emit a canonical domain-separated `artifact` signature envelope. |
| `verify-file --file FILE --sig SIG --pubkey PUB` | Verify a regular artifact strictly (RFC 8032) against its Ed25519 signature and public key. Exit `0` valid, `3` invalid. |

`verify`, `audit`, and `gate` accept optional Ed25519 verification flags:
- `verify --bundle SOURCE [--sha256 PIN] [--sig SIG --pubkey PUB]`
- `audit --plan FILE --bundle SOURCE --sha256 PIN --pg MAJOR [--require-docker] [--sig SIG --pubkey PUB]`
- `gate --plan FILE --policy FILE --pg16 SRC --pin16 HEX --pg17 SRC --pin17 HEX [--require-pg18 --pg18 SRC --pin18 HEX] [--pubkey PUB --sig16 SIG16 --sig17 SIG17 [--sig18 SIG18]] [--native-lab]`

When `--pubkey` is passed to `gate`, all submitted evidence signatures must verify strictly against the trusted key or active keys in the keyring (`pgchangeproof.keyring/1`). All submitted records must have the same supported engine version. Legacy pairs remain available. CI requires all three majors and supplies --require-pg18.

## Analysis controls

`inspect` includes an optional `analysis` projection for evidence from 1.2.0 onward. `gate` adds the same projection per version and an aggregate `comparison`. The original evidence verdict is independent of additional review controls.

| Gate option | Effect |
|---|---|
| `--max-risk N` | Inclusive ceiling from 0 to 100. Missing analysis or missing comparable plans cannot pass. |
| `--require-schema-match` | Require the baseline and final scoped catalog digests to agree across all majors. |
| `--require-rollback` | Require a verified explicit inverse for every major. A dump restore or failed forward transaction does not qualify. |

See [analysis](ANALYSIS.md) for examples and the limits of these checks.

## Multi-major gate

`gate` returns schema `pgchangeproof.gate/1` with `allow`, `verdict`, `runtime`, `input_sha256`, `policy_sha256`, `signatures_verified`, `signer_key_id`, and per-version rows. Only exit `0` with `allow: true` authorizes a merge. Exit `1` indicates a proven failure, `2` invalid input or incompatible policy, `3` inconclusive evidence, diagnostic-only native mode, or invalid binding/signature.

## Offline acceptance example

```bash
exe="./bin/pgchangeproof" # or .\bin\pgchangeproof.exe on Windows
arc=recordings/docker17/safe.pcpe
pin=$(python3 -c 'import json; print(json.load(open("recordings/docker17/pins.json"))["safe"])')
"$exe" verify --bundle "$arc" --sha256 "$pin"
"$exe" audit --bundle "$arc" --sha256 "$pin" --pg 17 --require-docker --plan examples/ledger/safe.json
"$exe" verify-file --file SHA256SUMS --sig SHA256SUMS.sig --pubkey keys/release-2.4.0.pub
```

## Public commands

| Command and parameters | Effect |
|---|---|
| `doctor --pg 16`, `--pg 17` or `--pg 18` | Checks local PATH versions of `postgres`, `initdb`, `pg_ctl`, `pg_dump`, `pg_restore` and `trueup`. |
| `doctor --docker` | Queries local Docker server version (Linux only). |
| `check --plan FILE` | Validates plan structure and referenced SQL files without executing SQL. |
| `run --plan FILE --out DIR` | Native lab mode with two fresh local PostgreSQL clusters. |
| `docker --pg MAJOR --image ID --plan FILE --out DIR` | Resource-limited isolated Docker worker (Linux only). |
| `cleanup` | Reclaim abandoned Docker leases under the same HOME (Linux only). |
| `pack --bundle DIR --sha256 PIN --out FILE` | Validate directory and publish portable `.pcpe` archive atomically. |
| `unpack --bundle FILE --sha256 PIN --out DIR` | Validate `.pcpe` archive and export a fresh directory atomically. |
| `verify --bundle SOURCE [--sha256 PIN] [--sig SIG --pubkey PUB]` | Validate integrity and optional Ed25519 signature offline. |
| `audit --bundle SOURCE --sha256 PIN --pg MAJOR --plan FILE [--require-docker] [--sig SIG --pubkey PUB]` | Bind evidence to reviewed plan/SQL, optional signature, and return recorded verdict exit status. |
| `judge --bundle SOURCE --policy FILE [--sha256 PIN]` | Re-evaluate verified measurements under changed policy thresholds. |
| `lint` | Static SQL and execution-plan risk linting without opening PostgreSQL. |
| `keyring` / `verify-sums` | Multi-key Ed25519 trust store creation and native Rust `SHA256SUMS` verification. |
| `verify` / `audit` / `inspect` / `judge` | Offline integrity, binding, sanitized inspection, and policy replay. |
| `keygen` / `sign` / `verify-file` | Ed25519 signing and artifact verification commands described above. |

Successful commands emit one JSON object on stdout. Exit codes: `0` pass/valid, `1` demonstrated failure, `2` invalid input or existing destination, `3` inconclusive/invalid evidence or signature, `4` runtime/tool/publication failure, `130` interruption.

## Profiled workloads and calibration

- Add a sorted list of one to three distinct values in `workload.profile_keys` to a version 2 plan. The numbers must be within the existing key range. Empty or omitted disables the additional executions.
- Use `inspect` to view per-query `analysis.profiles`. The zero-based slot refers to the corresponding position in the reviewed list.
- Add `--max-profile-cost-bps 20000` to `gate` to block estimates over twice the baseline. A higher ratio fails even if the primary query is unchanged. An absent, incomplete or zero-denominator comparison makes the control inconclusive unless a violation already blocks the run.
- Use `calibrate --plan PLAN --pg MAJOR --pubkey TRUST --run DIR --run DIR --run DIR` for signed repeated measurements. Each directory must contain `manifest.sha256`, `evidence.pcpe` and `evidence.sig`. Optional settings are `--floor-us` and `--relative-bps`. This diagnostic command cannot grant admission.

See the [calibration contract](CALIBRATION.md) for formulas, reproducible examples and exit codes.

## Current-engine and signer requirements

Use `gate --require-current-engine` for a live decision that must match the verifier build version. Use `--require-single-signer` with `--pubkey` and one signature per major to require a single active key. The second flag is independent of the engine pin. A missing required argument returns 2. An identity or engine mismatch returns 3. Use `scripts/matrix_200.py` to exercise both with three majors. For the distinct operator commands `approve` and `promote`, see [the signing guide](RELEASE.md).

## Large-table measurements and advice

```sh
pgchangeproof stress --pg 17 --rows 1000000 --clients 8,32,64 --repeats 5 --queries 64 > pg17.json
```

The stress command writes pgchangeproof.stress/1 JSON after a complete experiment. It returns 0 for a completed diagnostic, 2 for invalid arguments, 4 for a failed experiment and 130 for an observed interruption. Discard any redirected output after a nonzero exit. Use the [concurrency lab guide](STRESS.md) for signing, paired review and the per-migration advice command.

## Concurrent readers, writers and transactions

```sh
pgchangeproof contention --pg 17 --rows 10000000 --operations 256 --hold-seconds 30 > pg17.json
```

The required major is 16, 17 or 18. Optional row count is 100,000 through 10,000,000. Operations per client per round range from 32 through 512. The minimum lock hold is configurable from 3 through 120 seconds. The example uses all defaults. Short runs support development. Only the complete default profile qualifies for the signed three-server review.

A completed and cleaned lab prints one `pgchangeproof.contention/1` object and returns 0. Invalid arguments return 2. An unexpected result or server mismatch returns 4. An observed interrupt returns 130. Discard redirected output after any failure. The [mixed workload guide](CONTENTION.md) covers signed replay and timing semantics.

## Durability and crash recovery

```sh
umask 077
mkdir -m 700 scratch
pgchangeproof endurance --pg 17 --scratch scratch --seconds 1800 > pg17.json
```

The Linux runner accepts PostgreSQL 16, 17 or 18. Supply a private disk-backed scratch parent. Choose 30 to 7,200 seconds in 30-second increments. The default is 1,800 seconds. Progress goes to stderr. A successful run prints one `pgchangeproof.endurance/1` object after cleanup. Exit 2 means invalid arguments, 4 means an experiment failed and 130 means interruption. Discard partial output. See the [durability protocol](ENDURANCE.md) for the three-server launcher, WAL observer, signature checks and offline review.

## Daily soak and recovery

```sh
pgchangeproof soak --pg 17 --scratch "$PRIVATE_DISK" --minutes 1440 > pg17.json 2> progress.jsonl
python3 -I scripts/recovery_lab.py --pg 17 --scratch "$PRIVATE_DISK" > pg17-r1.json
```

Use matching PostgreSQL tools on PATH and an existing mode 0700 disk directory on Linux. The Rust runner accepts 1 to 1,440 minutes. It emits minute summaries to stderr and the final receipt to stdout after two crash checks. Discard output if either command fails. Progress logs cannot replace a receipt. For a complete signed run across all three majors use the [campaign runner](RECOVERY.md). The default offline reviewer returns 3 on invalid or missing evidence and 0 on a verified set.

## Check a standby observation

Run `pgchangeproof ha-check --stdin` with a single JSON snapshot. Exit 0 means the candidate passes the supplied checks, 1 lists blocking reasons and 3 rejects malformed evidence. The command reads at most 4,097 bytes to enforce a 4 KiB limit. It has no database side effects. For a separate VM trial see [network partitions](PARTITION.md). See the [high availability protocol](HA.md) for the input, reason order and trust boundary.
