# Validation for 1.5.0

This is an unpublished lab candidate. The recordings are synthetic. No production system or production key was used.

## Database results

| PostgreSQL | Backfill first | Constraint first |
| --- | --- | --- |
| 16.16 | 2 committed | 0 committed, 23502 |
| 17.12 | 2 committed | 0 committed, 23502 |
| 18.7 | 2 committed | 0 committed, 23502 |

The Linux Docker runs used separate disposable clusters. Each successful rehearsal scored 25 and each failed rehearsal scored 75. The two groups returned gate exit codes 0 and 1. The signed replay is recorded in `docs/matrix-150.jsonl`. The musl replay produced identical JSON.

## Verification scope

- Local preflight passed 25 of 25 checks. The workspace ran 60 Rust tests. The separate qualification suite ran 17 checks. See `docs/v1-preflight.json` and its hashed logs.
- Eight local migration events and two release events produced the expected decisions with act. The harness substitutes recorded Docker evidence and uses local artifact transport. The release harness uses small companion packages. See `docs/actions-150.txt` and `docs/release-actions-150.txt`.
- Chromium exercised the report, demo, risk boundary, decision export, 13 guides, Markdown export, all seven dashboard tabs and WebCrypto verification at 390 and 1366 pixels. No external HTTP requests or page errors were recorded. See `docs/browser-150.txt`.
- The site checker verifies the content policy hash, packaging inventory, guide text, receipt references and exact CLI decision data. A hash in the HTML restricts execution. Authenticity still requires a trusted external digest or signature.
- Linux GNU and musl binaries ran locally. The Windows GNU target cross-compiled. The Apple Silicon workspace passed Cargo check. Native Windows and macOS execution, Safari and Firefox testing remain outstanding.

## Release boundaries

Production keys, hosted GitHub permissions, OIDC provenance and domain publication were outside this lab run. Use an independent trust source and repeat the hosted checks in the [release guide](RELEASE.md) before promotion. The source and full packages contain signed inventories. The standalone HTML and static ZIP have outer SHA-256 checksums. Neither carries an independent production signature.
