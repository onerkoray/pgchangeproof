# PgChangeProof 2.3.0 validation

**Decision on 26 December 2026 — development preview.** The 24-hour qualification is outstanding. No production release was signed or published. The measurements below come from new trials of the 2.3.0 binary on one shared host.

## Two Linux virtual machines

| PostgreSQL | Link down (s) | Replay catch-up (ms) | First new acknowledgement (s) | Missing acknowledgements | Duplicate rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16.16 | 10.902 | 686.372 | 14.937 | 0 | 0 |
| 17.12 | 10.767 | 678.463 | 14.859 | 0 | 0 |
| 18.7 | 10.879 | 693.539 | 14.983 | 0 | 0 |

Each version ran once. The standby NIC was disabled in both directions. The primary committed 1,000 rows while disconnected. The stale and unfenced promotion checks both blocked. After reconnection the controller observed full catch-up and configured synchronous replay. Two clients wrote concurrently. The primary VM stopped abruptly during an active transaction. Each client recorded one acknowledged write before loss and three after promotion. A restart on timeline 2 preserved 1,008 rows.

The acknowledgement timer includes the VM stop, fencing checks, promotion, client timeouts, retries and polling. The two guests used separate kernels, a private virtual network and memory-backed storage on one host. Partition and writer loss were sequential. The results cannot establish performance on independent physical machines or during simultaneous faults.

The initial image build restricted executable permissions. One PostgreSQL 18 setup attempt also used host wrappers. Only complete runs with executable guest clients are included. The builder now checks client format and permissions.

## Local synchronous quorum

| PostgreSQL | One standby (ms) | Wait observed (ms) | Resume (ms) | Stop to first write (ms) |
| --- | ---: | ---: | ---: | ---: |
| 16.16 | 15.515 | 2023.483 | 80.383 | 274.109 |
| 17.12 | 16.900 | 2023.033 | 85.612 | 231.304 |
| 18.7 | 17.202 | 2025.301 | 89.408 | 270.768 |

Each local trial used a primary and two replicas. The two-second wait was intentional. Resume starts at the request to restart one standby and ends with client success. The local cutover timer ends after a direct write and excludes the VM client retry loop. These timings measure different operations. All three local trials retained 1,003 rows after restart and suppressed duplicate retries.

## Ten-minute recovery campaign

| PostgreSQL | Updates | Verified rows | WAL bytes | Restart checks | Recovery drills |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16.16 | 23,484 | 100,000 | 96,209,871 | 2 | 3 |
| 17.12 | 23,493 | 100,000 | 93,203,928 | 2 | 3 |
| 18.7 | 23,485 | 100,000 | 92,957,634 | 2 | 3 |

Four paced clients per major completed 70,462 updates in total. The three runs overlapped in wall time. Nine drills covered physical and logical restore, a damaged backup, replay lag, promotion and point-in-time recovery. Five signed journal entries matched all 30 one-minute samples. An eight-minute snapshot was verified during the run and the final snapshot extended that head. Both copies were local. No external storage durability claim follows.

The ten-minute campaign started before the final executable-binding change. It supports journal reconciliation only. A separate one-minute smoke run on all three versions exercised binding creation, signed export and rejection of an unrelated binary digest. Neither profile can qualify a release. An earlier interrupted campaign has no surviving complete signed set. No hours were carried forward.

## Engineering checks

- The offline gate passed 46 of 48 steps. Both recovery_replay and recovery_controls correctly rejected missing daily evidence. The default site build also blocks. Only the explicit preview is distributed.
- Rust formatting and Clippy passed. The workspace ran 67 tests. The M1–M3 compatibility suite covered 88 cases. Eleven journal and quorum controls and eight VM recording controls passed.
- Six fresh Docker rehearsals produced the expected decisions. Backfill first passed on all majors. Constraint first failed with SQLSTATE 23502 before any committed step. The Linux musl CLI replay matched GNU output.
- Local act runs exercised ten PR, queue and manual cases and two release handoffs with local artifact substitutes. One mismatched PostgreSQL 18 input correctly blocked qualification. No GitHub-hosted run, live merge rule or production attestation was exercised.
- Linux GNU and musl x86-64 binaries ran locally. Windows x86-64 GNU was cross-compiled. Apple Silicon received a Cargo target check. Native Windows, Windows MSVC packaging and native macOS execution remain unverified.
- The laboratory keys authenticate the supplied inventory and recordings. Production signing and publication remain disabled. Independently verify key provenance before relying on a package.

## Distribution checks

A clean, locked, offline GNU/Linux build reproduced the executable byte for byte on the same toolchain. Its SHA-256 digest is `6b43e0a91c9b37d6e955759910fb5f1132c6bbe3ace6c572205aeef763c64b13`. The 147-component SBOMs are in sbom/. The offline dashboard contains 317 records and 21 guides. Chromium tests covered the quorum export and journal display, VM evidence, history, interactive demo, mobile and desktop navigation, signature verification and tamper rejection. The 390 px and 1,366 px runs observed no external requests. A separate layout sweep covered twelve widths between 320 and 1,920 px.

The two source inventories use a disposable package identity. Verify each SHA256SUMS and its signature before adding files to an extracted directory. The source-only archive omits executables and generated site assets. The full archive contains the Linux installer and cross-built executables. The top-level checksum list covers the five separate deliverables and has no production signature.

## Evidence map

The current machine-readable outputs are docs/partition-230.json, docs/quorum-230.json, docs/canary-230.json, docs/matrix-230.jsonl and docs/v1-preflight.json. Signed raw inputs live in partition-recordings, quorum-recordings, canary-230, smoke-230 and qualification-recordings. See [Release readiness](READINESS.md) for exact replay commands, operating limits and the remaining release requirements.
