# Validation report · PgChangeProof 1.1.0

24 December 2026 · Linux x86-64 · Unpublished lab candidate

## Result

The final run satisfied 18 of 18 local preflight checks. The Rust workspace passed 49 tests with formatting and Clippy enforced. Each of the 88 historical replay cases passed. The additional PostgreSQL 18 migration suite and the signed three-version matrix are separate from the historical count. See [preflight](v1-preflight.json), [migration results](pg18-migrations.txt), [signed decisions](matrix-110.jsonl) and [release controls](release-controls.txt).

## Database evidence

Native PostgreSQL binaries and a separate Linux guest running Docker Engine 28.5.2 with cgroup v2 were used. Docker ran under QEMU software emulation. Each version used a dedicated disposable guest with a locally assembled worker and trueup 0.8.2. Each worker ran the CLI whose SHA-256 is recorded in the preflight report. The guest harness checked that the Docker container list was empty after each run. Native and Docker evidence is located under `validation/<runtime><major>/<case>/`. Each directory includes a manifest pin, PCPEV01 archive and Ed25519 signature.

| Runtime | Server | Safe audit | Partial audit | Low sample audit | Safe post p95, µs |
|---|---|---:|---:|---:|---:|
| Docker | 16.16 | 0 | 1 | 3 | 8,990 |
| Docker | 17.12 | 0 | 1 | 3 | 6,245 |
| Docker | 18.7 | 0 | 1 | 3 | 4,831 |
| Native | 16.16 | 0 | 1 | 3 | 48 |
| Native | 17.12 | 0 | 1 | 3 | 5,063 |
| Native | 18.7 | 0 | 1 | 3 | 3,534 |

All 18 records passed signature, manifest, input and inspection checks. Both Linux builds returned byte-identical decision reports. The safe Docker gate allowed admission. The safe native gate returned 3 because native diagnostics cannot approve a merge. All partial migrations returned SQLSTATE 23502. The low-sample plan completed 120 observations against a minimum of 150. The safe plan completed 200 post-migration observations. These are individual emulated or local trials. They do not rank server versions or predict production performance.

The native PostgreSQL 18 suite also covered safe migration, concurrent indexing, transaction rollback, partial commit, autocommit failure, a deferred constraint error, statement timeout, syntax rejection and index failure. See `migrations/native18` for the nine pinned snapshots. These additional nine were run natively only.

### Earlier attempts

An initial native PostgreSQL 18 start needed its runtime libraries configured in the disposable lab. A preliminary Docker 16 run stopped while building the synthetic fixture. During a preliminary Docker 18 run the largest polling gap reached 250,279 µs against a 250,000 µs ceiling. That run was correctly inconclusive. The final build used the project-scoped Docker label and repeated all cases with less parallel build load and the same policy. The table reports the complete final matrix. No performance threshold was relaxed. For upgrades, clean up any workers from previous versions with the matching old CLI before changing versions. The new cleanup label does not claim earlier containers.

## Automation and signing

[Local act replay](actions-110.txt) exercised five events using act 0.2.99, real pinned artifact actions and a local artifact server. One pull request passed. Setting a 7,000 µs review threshold blocked the merge group solely on PostgreSQL 16. Raising the minimum sample count yielded an inconclusive block. Corrupt evidence was invalid. Omitting the PostgreSQL 18 job blocked upstream. The live database runs were separate from these artifact replays. All four workflow files passed actionlint 1.7.9 and the pinned-action audit.

The offline promotion test used a temporary key to sign a reviewed package, then verified a fresh installation. It rejected an incorrect digest, extra member, lab public key and existing destination. The signed receipt tests required all three majors and checked substituted signatures, pins, receipt seals and mode mismatch. The two Rust dependency inventories passed the CycloneDX 1.5 and SPDX 2.3 schema checks with 147 components and no unknown license entries. No GitHub-hosted run, protected environment approval, production attestation, live ruleset, public upload or production signature was performed.

## Platform coverage

| Target | Local verification |
|---|---|
| x86_64-unknown-linux-gnu | Rust 1.89.0 locked release build, workspace tests, database runs, packaging, installation and promotion |
| x86_64-unknown-linux-musl | Cross-build, version command and full signed matrix replay |
| x86_64-pc-windows-gnu | Linked PE32+ x64 binary and checked imports. A local Wine launch stopped at the environment socket restriction before the CLI ran |
| aarch64-apple-darwin | Locked Cargo check of all workspace targets. No linking, signing or execution |
| x86_64-pc-windows-msvc | Configured in the native workflow. No local MSVC build |

Native Windows and macOS execution remains a release requirement. The Docker path targets Linux. See [release engineering](RELEASE.md) for the distinction between CI provenance and offline installer signatures.

## Distribution and privacy

The source archive omits `bin/`, `dist/` and generated HTML. The lab archive includes three binaries, a signed Linux installer package, an offline site and the same source. Each archive carries its own strict signed inventory. Compare the outer ZIP hash and the release key against a trusted independent channel before relying on identity.

Old workstation reports and binaries were excluded. New binaries were built with source path remapping and stripped symbols. Scans covered local home and workspace paths, email patterns, private-key payloads, sensitive file extensions and nested ZIP members. Additional review checked project-specific personal name and domain markers. Tests construct synthetic personal-data examples at runtime. These are pattern checks, not a guarantee against arbitrary encoded data. The delivered files contain public lab identities only.

The [browser checks](browser-110.txt) covered 390 px and 1366 px layouts, dark mode, single-version policy veto, the 139-record catalogue, active and revoked keys, a mismatched signature, altered bytes, SBOM search and zero external requests. The UI loads English content by default.
