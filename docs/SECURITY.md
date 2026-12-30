# Security and Signing Specification

## Memory and Static Safety

All five workspace crates (`pcp-spec`, `pcp-policy`, `pcp-evidence`, `pcp-sign`, `pcp-cli`) enforce:

```toml
[workspace.lints.rust]
unsafe_code = "forbid"
```

Secret key seeds generated or loaded by `pcp-sign` are held inside `zeroize::Zeroizing<[u8; 32]>` buffers so key material is wiped on drop. On Unix systems, secret key files are created exclusively with `create_new(true)` and permissions `0o600`. On all platforms, key and signature loaders check `symlink_metadata()` to reject symlinks and enforce strict byte limits (`4 KiB` for keys, `8 KiB` for signatures).

## Ed25519 Signing (`pcp-sign`)

PgChangeProof M5 adds cryptographic producer identity using pure-Rust `ed25519-dalek` 3.0 with **strict RFC 8032 verification** (`VerifyingKey::verify_strict`) to prevent signature malleability and small-order key attacks.

### Key Identifier

Each keypair carries a deterministic 16-character lowercase hex identifier:

```text
key_id = SHA-256(ed25519_public_key_bytes)[0..16]
```

### Canonical Domain-Separated Messages

Signatures bind an explicit protocol version, subject domain, exact digests, and signer key ID. An `artifact` signature can never verify as an `evidence` signature, and vice versa.

- **Evidence bundle (`subject: "evidence"`)**:
  ```text
  pgchangeproof.sig.v1\n
  evidence\n
  <manifest_sha256>\n
  <archive_sha256>\n
  <key_id>\n
  ```
- **Release artifact (`subject: "artifact"`)**:
  ```text
  pgchangeproof.sig.v1\n
  artifact\n
  <file_name>\n
  <file_sha256>\n
  <key_id>\n
  ```

Signature files (`pgchangeproof.signature/1`) must match canonical pretty-printed JSON with a trailing LF newline; extra fields, compact rewrites, or trailing bytes fail closed with exit code `3`.

## Key Lifecycle and Rotation

1. Generate CI or release signing keys offline in a trusted environment (`pgchangeproof keygen --secret ... --public ... --label ...`).
2. Store only the **public** key (`*.pub`) in the protected target branch (for example via repository config or pinned secret distribution). Never commit production secret keys (`*.key`) to Git.
3. For key rotation:
   - Generate a new keypair with a distinct `--label`.
   - Deploy the new public key to verifiers while retaining audit records of the previous `key_id`.
   - Switch producers to the new secret key, verify a full three-major gate run, and revoke/archive the old secret key.
The historical demo public key is for fixture replay only. Its private half was distributed in 1.0.0 and is excluded from 1.0.1. Trust neither that key nor the local test keys as production identities.

## CI Trust Boundary

- `migration.yml` and `release.yml` pin all GitHub Actions to 40-character commit SHAs, declare `permissions: contents: read`, disable `persist-credentials`, and never use `pull_request_target`.
- Optional Ed25519 enforcement in `ci/exchange.py`:
  - Setting `PCP_SIGN_KEY` on producers signs `evidence.pcpe` into `evidence.sig` and binds `signature_sha256` and `signer_key_id` into `receipt.json`.
  - Setting `PCP_SIGN_PUBKEY` on the admission verifier requires `evidence.sig` in every submitted delivery and enforces signature verification.
  - Unsigned mode remains available for backward compatibility with M4 tests when neither variable is set.
### Multi-Key Trust Store (`pgchangeproof.keyring/1`)

All verification commands accept either a single `pgchangeproof.public-key/1` file or a canonical `pgchangeproof.keyring/1` JSON trust store (`1–32` unique keys, sorted by `key_id`, at least one `active: true`). During zero-downtime key rotation, both old and new keys are marked `active: true`; after producers switch over, the old key is marked `active: false` (`pgchangeproof keyring --revoke <KEY_ID>`) and fails closed with exit `3`.

- `gate.rs` additionally enforces engine-version equality across every submitted major.

## Cross-Platform Integrity Guarantees

- **Linux / Unix**: `pcp-evidence` retains `rustix` `O_NOFOLLOW | O_NONBLOCK`, `RENAME_NOREPLACE` atomic publication, `mode(0o600)` directory members, and parent-directory `sync_all()`. Docker worker execution enforces read-only root, dropped capabilities, `no-new-privileges`, `network=none`, PID/memory/CPU cgroup v2 caps, and cleanup confirmation.
- **Windows (offline verification / signing / SBOM / packaging)**: `pcp-evidence` checks `symlink_metadata()` before bounded reads and publishes archives via exclusive `OpenOptions::create_new(true)` (with temp cleanup on write error) and directories via exclusive `fs::create_dir` (refusing to overwrite existing files or empty directories). Live Docker rehearsal remains Linux-only and fails closed with exit code `4` (`docker unavailable`).

## Analysis and recovery

A migration or inverse script is executable SQL. Review both, keep fixtures synthetic and never use native diagnostic mode on untrusted workloads. Catalog and relation hashes are pseudonymous identifiers. Low-entropy names can still be guessed. The probe uses a read-only role and stores an operator projection instead of raw EXPLAIN output. The engine never connects to a user-supplied production server. A passing lab inverse establishes the declared checks on that fixture only.

### Measured plan opt-in

Setting profile_keys executes each approved probe up to three extra times per side. Use synthetic fixtures and reviewed, deterministic read-only queries in disposable environments. Each measurement uses a fresh probe connection, an explicit read-only transaction, a bounded statement timeout and rollback. Read-only transactions cannot prevent every external effect of functions. Profiles can warm caches. Avoid production secrets, sensitive names and unreviewed extensions. The identity of the signer and selection of representative trials remain operator responsibilities.

## Independent release roles

The approver verifies source provenance using GitHub and signs the selected candidate and qualification hashes with a separate Ed25519 identity. The offline signer repeats the database decision from the approved checkout, verifies the authorization against a separately distributed approver public key and requires its own approved public key. Protect those public files and the verifier from modification. The local operator controls the trust inputs. Distinct keys cannot establish that two different humans participated. Enforce separation through operator accounts, an external audit log and protected environment reviewers.

The approval window is 24 hours. Reusing a valid approval for the same bytes and destination key during this window is possible in a fresh output location. Retain an issuance ledger if one-time use is required. A signing station needs a trustworthy clock. Revoke authorization operationally by withdrawing the approver key from the station and blocking outstanding requests. No production signing material is committed.

## Endurance runner

Run the Linux endurance command with a private, mode 0700 scratch parent and a restrictive umask. It invokes trusted local PostgreSQL utilities, stat and dd. Never use a shared parent or put unreviewed binaries on PATH. The elevated PostgreSQL role, temporary credentials, diagnostics and immediate shutdown commands are confined to the disposable lab. The WAL observer samples metadata only. Never share raw cluster directories or server logs.
