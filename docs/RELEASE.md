# Release engineering

## Trust model

The public-key files in this snapshot identify local experiments. Preview 2 is public and carries lab signatures only. The [hosted review](HOSTED-2.4.0.md) separates subsequent builds from the original campaign. Keep the production approver, release signer and evidence producer under independent custody. Protect the reviewed checkout and trusted CLI on each station. Treat the downloaded files as data. The promotion tools never execute a downloaded candidate.

## Daily prerequisite

Both stations must follow the [daily procedure](READINESS.md). Authenticate the campaign key digest through a separate channel. Supply the reviewed GNU/Linux candidate from the same qualification bundle even when targeting Windows or macOS. Each station verifies the signed binding, journal, final receipts and [acceptance limits](READINESS.md) before using its key. The campaign must have committed to the same `ops/acceptance.json` as the reviewed checkout.

## Build and qualify

1. Review the release commit, ordered changes, fixture, policy, pinned actions, Cargo.lock, SBOMs and installer. Restrict tag creation, protect the production environment and require reviewers. Configure GitHub artifact attestations for the repository. Keep the branch ruleset disabled until its check names and merge queue have been exercised.
2. The release workflow builds three unsigned candidates for Linux GNU x64, Windows MSVC x64 and Apple Silicon. Manual dispatch builds candidates only. A tag push must match the exact Cargo version. The three separate Linux rehearsal jobs run the ordered SQL from the tag in disposable PostgreSQL 16, 17 and 18 Docker workers.
3. The qualification job accepts exactly three candidate files and three evidence directories from the same attempt. It reconstructs the staged input, requires the current engine, risk at most 49, matching catalogs and passing recorded and reviewed policies. It binds the resulting decision, archive digests and source identity in `qualification.zip`. Rerun the entire workflow after an incomplete attempt.
4. Only the protected tag job requests OIDC and attestation write permissions. It has no checkout and executes no candidate. It attests all three candidate ZIPs and the qualification ZIP, verifies workflow and source identity and uploads the provenance bundle. It does not create a release or publish a package. Preserve all artifacts before their retention period ends.

## Prepare the authority policy

Both stations require an independent policy file and its SHA-256 digest. Generate the file outside the repository using the public keys only. Set the target to match the selected artifact. The output path must be new.

```bash
python3 -I scripts/promote.py prepare-authority \
  --repository "$REPOSITORY" --target x86_64-unknown-linux-gnu \
  --approver "$APPROVER_PUBLIC_FILE" --pubkey "$RELEASE_PUBLIC_FILE" \
  --authority "$AUTHORITY_FILE" --hours 24
```

Review the two full public key file digests, target, repository, release version, valid_from and expires values. Supply any previously retired IDs with repeated `--revoke` flags. The generator rejects either selected identity if revoked. Distribute the approved authority_sha256 as AUTHORITY_SHA256 through an independently protected channel. Keep the latest approved pin on both stations. A hash read from the candidate or an untrusted file is insufficient.

The canonical pgchangeproof.authority/1 document uses sorted JSON keys, compact separators and one trailing LF. Lifetime is 1 to 744 hours. Both stations require a trusted clock. On revocation, withdraw old pins and disable affected keys on both stations, prepare a fresh policy and obtain a new approval. An offline signer cannot learn about revocations without that update. Never place private keys in the repository, in candidate jobs or in artifacts.

## Review and authorize

The former digest-only promotion interface is retired. Use Bash, Python 3.11 or later and a trusted installation of this exact CLI. Work from the independently reviewed release commit on both machines. Obtain expected repository, full commit, run, attempt, target and both SHA-256 values through the approval process. Check those values against the GitHub run and review the database decision. Select one candidate per approval. Authenticate both public key files independently.

On each station, set these common arguments using the appropriate local paths. The candidate and qualification digests are lower-case hex. The target may also be x86_64-pc-windows-msvc or aarch64-apple-darwin.

```bash
common=(
  --daily-run "$DAILY_RUN" --daily-key-sha256 "$DAILY_PIN"
  --linux-candidate "$LINUX_CANDIDATE"
  --authority "$AUTHORITY_FILE" --authority-sha256 "$AUTHORITY_SHA256"
  --repository "$REPOSITORY" --commit "$REVIEWED_COMMIT"
  --run "$RUN_ID" --attempt "$ATTEMPT"
  --target x86_64-unknown-linux-gnu
  --candidate "$CANDIDATE" --approved-sha256 "$CANDIDATE_SHA256"
  --qualification "$QUALIFICATION_ZIP" --qualification-sha256 "$QUALIFICATION_SHA256"
  --verifier "$TRUSTED_CLI" --approver "$APPROVER_PUBLIC_FILE"
  --pubkey "$RELEASE_PUBLIC_FILE" --approval "$APPROVAL_DIRECTORY"
)
```

The approval host needs an authenticated GitHub CLI with [attestation verification](https://cli.github.com/manual/gh_attestation_verify) and access to the repository. Confirm support for the signer-workflow, source-ref, source-digest and deny-self-hosted-runners flags before enabling the job. The command verifies both the candidate and qualification with GitHub, using the exact tag, repository, source commit and release workflow. It then creates a new approval directory containing approval.json and its detached signature.

```bash
python3 -I scripts/promote.py approve "${common[@]}" --key "$APPROVER_SECRET_FILE"
```

Transfer the original archives, the approval directory and the approved context to the isolated station. Do not transfer the approver private key. The approval expires after 86,400 seconds or when the authority expires, whichever comes first. The signature binds the release public key, approver public key, source, selected target, package digest, qualification digest and decision.

## Sign offline

The signed release manifest includes a promotion record containing the scope and SHA-256 digests of the approval, authority, candidate, qualification and decision. Match these values against the operator records during an audit. No repository name, private path or actor is added to this record.

The release signer checks the trusted clock, reviewed checkout, operator approval and both archive digests. The same three-version gate is recomputed locally from the archive. The verifier checks the native binary format, complete file inventory, hashes, SBOMs, license, change log and installers. The signer signs SHA256SUMS and release-manifest.json, verifies both signatures and moves the staged files into a new directory.

```bash
python3 -I scripts/promote.py promote "${common[@]}" \
  --key "$RELEASE_SECRET_FILE" --out "$NEW_RELEASE_DIRECTORY"
```

The CLI exposes no option to skip GitHub verification when issuing a production approval. The test-only laboratory scope has a separate identity and is rejected by the production interface. Use private key files outside the repository with owner-only permissions on Unix or restricted account ACLs on Windows. Keep public trust files under the operator's control. The current implementation uses file-based Ed25519 keys. Hardware-backed signing, Windows Authenticode and Apple notarization remain separate deployment tasks. See [security boundaries](SECURITY.md) for expiry and replay considerations.

## Rehearse custody

Run `scripts/station_drill.py` as root on a disposable Linux host before a real release. Producer, approver, signer and consumer use separate accounts. The signer runs in a network namespace without an interface. The drill checks that altered, expired, unpinned or revoked inputs are refused. It then signs, installs, rotates the signer and rolls back. Add `--daily-run` and `--daily-key-sha256` to exercise the production code path with a complete campaign. GitHub provenance is simulated, and the Windows and macOS candidates are placeholders. The bundled result is in docs/station-240.json. For a suspected compromise follow [withdrawal and incident response](INCIDENT.md).

## Install and rotate

```sh
python3 -I scripts/install.py --from "$NEW_RELEASE_DIRECTORY" \
  --prefix "$INSTALL_DIRECTORY" --version 2.4.0 \
  --pubkey "$RELEASE_PUBLIC_FILE" --verifier "$TRUSTED_CLI"
```

Start with a trusted installer. Verify the full public-key digest out of band. The installer checks the two signatures, platform, complete inventory, ZIP layout and hashes before staging a version check and replacing the previous executable. Keep the previous signed directory for rollback. Maintain separate evidence and release trust stores. Distribute a keyring with both active public keys before switching signers. Revoke the retired key after migration, distribute the updated ring and recheck active releases. Store approval records, provenance and final release digests together.

## Inventory scope

`scripts/generate_sbom.py --check` validates deterministic CycloneDX 1.5 and SPDX 2.3 documents for the locked Rust workspace. They include target-specific dependencies, not the entire build host, PostgreSQL distribution, system DLLs, Docker base system or Python runtime. Verify those separately. The portable source snapshot has its own signed SHA256SUMS. Generated archives use fixed timestamps and portable permissions. This does not guarantee bit-identical toolchains across machines.

## Development snapshot exports

Use the dedicated lab key outside the checkout. Supply a separate new output path for each invocation. Add `--source-only` to omit generated distribution assets and executables.

```sh
python3 scripts/package_workspace.py --binary "$TRUSTED_CLI" \
  --sign-key "$LAB_SECRET" --pubkey "$LAB_PUBLIC" --out "$OUTPUT_ZIP"
```

The script scans members, signs a sorted inventory and verifies the staged files before packaging. The two inventory files are ignored by Git. Keep the original ZIP intact for independent verification.
