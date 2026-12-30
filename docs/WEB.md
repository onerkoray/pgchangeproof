# Offline workspace

Open `PgChangeProof-2.4.0.html` directly, or serve the contents of the site ZIP from a static directory. The app is in English. All fonts, charts, scripts and rehearsal data are embedded. It uses no analytics, cookies or external API. The theme and filters stay in memory until you reload.

## Choose a view

| Route | Task |
| --- | --- |
| `#home` | Compare backfill and constraint-first outcomes on three PostgreSQL versions. |
| `#dashboard` | Check signatures, risk, transactions and latency. Export the selected recorded decision as JSON. |
| `#dashboard/recovery` | Inspect [synchronous quorum and journal results](READINESS.md), explore [network partitions](PARTITION.md), compare [writer cutovers](HA.md), export the HA study and inspect historical recovery timings. Review the [protocol](RECOVERY.md). |
| `#dashboard/endurance` | Explore the [durability lab](ENDURANCE.md), select a server and scrub through its WAL, latency and maintenance measurements. |
| `#dashboard/contention` | Compare readers and writers, inspect lock recovery and export the [mixed workload](CONTENTION.md) review. |
| `#dashboard/stress` | Compare signed stress measurements and export the review. See [concurrency lab](STRESS.md). |
| `#dashboard/history` | Compare projects or open a signed collector snapshot. See [project history](HISTORY.md). |
| `#demo` | Step through a recorded migration and try a stricter risk limit. |
| `#docs/start` | Read the first migration guide. Use / to search guides, Enter to open the first match and Escape to clear the search. |

The dashboard opens a specific tab from its URL, including `#dashboard/calibration` and `#dashboard/verifier`. Arrow keys move between tabs. The exported decision matches one row of the current CLI matrix. It contains receipt digests and a lab signer ID. The JSON export itself is unsigned. Retain the original bundles, pins and signatures.

## What the demo replays

The builder stages each fixture from `examples/qualification` and checks it against the recorded gate inputs. The accepted fixture contains an update followed by a constraint. The rejected fixture contains only the constraint, which fails on existing nulls. The interface illustrates the statements in order and presents recorded results at the end. The slider may veto a recorded pass. It cannot permit a failed run. The demo never executes SQL, connects to PostgreSQL or changes a CI decision.

## Read historical data

The catalogue covers 323 records. Six 2.4.0 Docker receipts drive the report. The 60 historical 1.4.0 through 2.3.0 receipts remain available through the version filter. Select Inspect evidence to filter by the chosen current receipt. The paired charts share a scale within the selected scenario. Separate server environments and short runs limit timing comparisons.

Workloads shows 75 native 1.3.0 measurements. Query, parameter and repetition selectors choose an operator trace. Four additional Docker receipts appear in the catalogue. Risk and drift covers 39 signed 1.2.0 records. The policy simulator uses 18 historical 1.1.0 records. Use the CLI for authoritative policy evaluation.

## Verify a file

The verifier checks PCPEV01 framing and file digests in browser memory. With a detached signature, WebCrypto Ed25519 checks the two signed hashes and the active key. The embedded key identifies 2.4.0 lab records. Supply an independently trusted public key or keyring for other evidence. An unsigned consistency check cannot identify a producer. Use the CLI if browser support is unavailable.

## Rebuild and test

Run in a clean Linux source extraction with the pinned Rust toolchain and Python 3.11 or newer. Every preflight step must pass. The build below uses an unsigned release manifest. Keep distribution signing separate.

```sh
cargo build --locked --release
export PCP_BIN="$PWD/target/release/pgchangeproof"
python3 scripts/preflight.py --offline
python3 scripts/package_release.py --binary "$PCP_BIN" --out-dir dist/release
python3 scripts/build_v1_app.py
python3 scripts/check_site.py --zip site.zip
```

For browser tests install the Python Playwright package and its Chromium runtime or set CHROMIUM_BIN to a compatible executable. Run `python3 scripts/test_v1_ui.py`. Without a completed daily campaign, only recovery_replay, daily_assessment and recovery_controls may fail. In that case add `--preview` to the last three scripts. The site workflow requires the completed campaign. It does not deploy or run Playwright.

## Deployment

Serve the eight files under dist/site over HTTPS. Keep the script bytes and CSP hash unchanged. Disable HTML rewriting or inline analytics. The local kit configuration preserves the shared type, palette, theme control and logo spacing. Personal credits, repository links, external registration and a canonical host are omitted. A host-specific social preview may require an absolute image URL after deployment. The bundled 1200 by 630 preview uses a relative path.

The build uses an explicit guide list and a small escaped Markdown subset. Edit the original documents in docs, update the index in scripts/site_docs.py for new guides and rebuild. Only trusted repository guides are compiled. Uploaded evidence is never rendered as Markdown.
