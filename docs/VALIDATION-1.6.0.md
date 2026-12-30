# Validation for 1.6.0

Unpublished Linux lab candidate. No production credentials or public releases were used.

## PostgreSQL

| Docker server | Backfill first | Constraint first |
| --- | --- | --- |
| PostgreSQL 16.16 | 2 committed, risk 25 | Rolled back, 23502, risk 75 |
| PostgreSQL 17.12 | 2 committed, risk 25 | Rolled back, 23502, risk 75 |
| PostgreSQL 18.7 | 2 committed, risk 25 | Rolled back, 23502, risk 75 |

All six fresh Docker runs used synthetic data and recorded cleanup. Three-major gates returned 0 and 1. The Linux GNU and musl replays of the signed receipts matched byte for byte. The previous six runs remain in qualification-150. See docs/matrix-160.jsonl.

## Automation

Local act runs exercised accepting and rejecting PRs, passing and blocking merge groups, insufficient samples, stricter risk, corrupt or missing evidence, a mismatched attempt and failed SQL. Two additional release scenarios covered a matching matrix and an unrelated PostgreSQL 18 plan. The harness uses disposable Git repositories, local artifact actions, recorded Docker outputs and synthetic companion packages. See docs/actions-160.txt and docs/release-actions-160.txt.

The local release suite ran 22 checks including policy pinning, validity windows, both role revocations, policy rotation and a signed Linux installation. The production contract exercised simulated GitHub attestation responses and temporary keys. Separate history tests cover queue identity, receipt association, duplicate or stale runs, alias conflicts and signature failures.

## Scope

The preflight report includes 27 checks, 60 Rust tests and the signed historical matrices. Linux GNU and musl ran locally. Windows GNU cross-compiled and the Apple Silicon workspace passed Cargo check. Native Windows and macOS execution, hosted GitHub permissions, OIDC attestations, real merge queue operation, production signing, website deployment and native Firefox and Safari validation remain outstanding.

## Dashboard and history

Chromium exercised both 390 and 1366 pixel layouts, project filters, risk selection, pagination, signed import, handling a modified file, restoration of the original lab data, WebCrypto evidence checks and all 14 guides. See docs/browser-160.txt. Four main views also passed viewport checks at 12 additional widths from 320 through 1920 pixels.

The collector separately signed a decision from the local act PR run. The browser recognized its signature and event. The two embedded sample projects contain eight three-major decisions from four engine versions. These are workload families for demonstration. A collector signature authenticates a selected snapshot, not a hosted workflow or its freshness.
