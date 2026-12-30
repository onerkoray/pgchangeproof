# Changelog

## 2.4.0 · Public preview 2

- Commit acceptance limits to the first signed interval of a daily campaign. Both signing stations refuse a day that exceeds one limit or uses other limits.
- Inject twelve faults into three database guests under load and recompute availability and durability from signed timestamps.
- Rehearse release custody with separate accounts, an isolated signer, key rotation, revocation and rollback.
- Stop a campaign when the wall clock jumps, even if the monotonic clock is continuous.
- Read SQL comments, quoted text and dollar-quoted blocks correctly in the lint command.
- Update the Ed25519 library and remove three packages from the dependency tree. No known advisory applies to the locked dependencies.
- Find numeric GitHub account URLs, root home paths and archive owners in the privacy scanner. Scan nested TAR archives.
- Take the download location of the external comparison tool from a repository variable. Its SHA-256 digest remains pinned.

## 2.3.0 · Historical preview

- Rehearse synchronous quorum loss and restart on PostgreSQL 16, 17 and 18.
- Verify a chain of signed progress records and export authenticated snapshots.
- Require a full day of reconciled recovery evidence bound to the GNU/Linux candidate at both signing stations.
- Refresh the VM partition trials, Docker receipts and offline recovery dashboard.

## 2.2.0 · Historical preview

- Run a network interruption and forced writer loss across two disposable Linux VMs.
- Confirm synchronous replay before the failure, retry ambiguous writes and reconcile both clients after restart.
- Verify signed VM records, display recovery timings and keep partial endurance telemetry separate from daily release evidence.

## 2.1.0 · Historical preview

- Check fencing, standby role, replay status and the required WAL position with ha-check.
- Compare two promotion paths, restore redundancy and route retry-safe writes after two cutovers.
- Replay signed high-availability drills and view per-major timings in the offline dashboard.

## 2.0.0 · Historical preview

- Capture uninterrupted minute-by-minute soak measurements with strict daily qualification.
- Rehearse streaming replication, promotion after fencing and first-write recovery.
- Verify physical and logical backups and restore two precise points from archived WAL.

## 1.9.0 · Historical candidate

- Measure sustained writes, WAL activity, checkpoints, automatic vacuum and disk I/O.
- Interrupt a private postmaster twice and reconcile every counter after WAL replay.
- Compare signed time series and recovery outcomes in the offline dashboard.

## 1.8.0 · Historical candidate

- Reconcile mixed reads and writes on ten million rows per PostgreSQL major.
- Exercise deadlock rollback, ordered retry, snapshot isolation and blocked writes under two long transactions.
- Verify signed measurements offline and explore read and write latency separately in the dashboard.

## 1.7.0 · Historical candidate

- Exercise large synthetic tables, concurrent readers, index removal and lock waits in disposable native PostgreSQL clusters.
- Replay signed stress samples and separate latency, throughput, plan and recovery findings.
- Add evidence-based recommendations and an offline performance dashboard. Keep lab diagnostics separate from admission.
- Retain the 1.6.0 Docker matrix under qualification-160.

## 1.6.0 · Historical candidate

- Bind PR and merge queue receipts to the source head, tested commit and event type.
- Require a time-bounded authority policy at both signing stations. Bind release provenance to the signed manifest.
- Collect privacy-reduced decision history and compare multiple projects in the offline dashboard.
- Add six signed Docker runs and preserve the 1.5.0 qualification set.

## 1.5.0 · Historical candidate

- Add a product homepage, migration dashboard, guided replay and searchable offline documentation.
- Compare step order on PostgreSQL 16, 17 and 18 with six fresh signed Docker recordings. Retain the previous six for replay.
- Link reports, downloadable decisions and source guides through local routes. Keep interactive policy experiments separate from CLI verdicts.

## 1.4.0 · Historical candidate

- Bind release artifacts and a replayable three-major Docker decision to the same source, workflow run and attempt. Require the current engine in the live gate.
- Separate approval and offline signing. Bind a 24-hour authorization to the qualification archive, the selected native package, the repository identity and both public keys.
- Extend optional signed handoff to sign the run receipt as well as the evidence. Require a single active producer and exact review controls. Keep pull request jobs free of signing keys.
- Add six signed Docker receipts, two release checks to preflight and an offline CI comparison view.
- Replace the single-command promotion interface with approve and promote subcommands. See docs/RELEASE.md before upgrading.

## 1.3.0 · Historical candidate

- Measure all configured workload probes at up to three reviewed parameter values. Capture redacted EXPLAIN ANALYZE shapes, actual rows, loop counts, worker counts and buffer activity.
- Report per-slot shape, join, cost, cardinality and I/O changes. Add an optional profile cost ceiling to the multi-version gate.
- Add signed repeated-run calibration with paired p95 changes, median absolute deviations, per-probe p50 and p99 summaries, and an explicit unstable state.
- Add a workload comparison dashboard, a skewed synthetic fixture and signed PostgreSQL 16, 17 and 18 trials. Preserve historical receipt checks and isolate inconclusive trials.

## 1.2.0 · Historical candidate

- Capture redacted PostgreSQL EXPLAIN JSON shapes and scoped public catalog fingerprints in the signed evidence payload.
- Compare before and after plans, flag an index-to-sequential scan change and report costs separately from the measured latency.
- Bind optional inverse SQL and a target schema digest to the reviewed input. Recheck the catalog, original contracts and protected rows after the inverse.
- Show risk factors, points and cross-major comparisons in the CLI and offline dashboard. Add risk, schema and rollback controls to admission.
- Preserve verification of earlier recordings. A missing historical analysis cannot satisfy a new analysis requirement.

## 1.1.0 · Historical candidate

- Expand rehearsal, audit, Docker workers, policy checks and signed evidence to PostgreSQL 18. Existing 16 and 17 evidence remains readable.
- Require three artifacts in the migration workflow. Include explicit pins and fail closed on missing signatures when signed mode is selected.
- Add native build jobs for Linux, Windows and Apple Silicon. Isolate attestation permissions in a protected tag job. Add an offline release promotion command.
- Remove user-specific build paths, historical logs and personal identifiers. Reject private files and scan nested archives before signing.
- Consolidate the historical lab pages in an English evidence explorer. Retain the earlier raw recordings and their signatures.

## 1.0.1

Added strict inventory checks, two signed live rehearsal matrices, installation checks and separate public trust stores. Removed distributed private signing material.

## 1.0.0

Added key rotation, revocation, SQL lint, signed checksum verification and offline WebCrypto checks. Treat the former demo key as public test material.
