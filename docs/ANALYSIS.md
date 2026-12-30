# Migration analysis · 1.2.0

## What to review

Start with the policy verdict. Then inspect the score, changes to the primary probe, scoped catalog changes and rollback evidence. The decision remains blocked if any required contract fails, even when a later inverse succeeds. A high review score can also block an otherwise valid run under the configured review ceiling.

The current release embeds the observations inside the signed PCPEV01 payload. The CLI revalidates the catalog fingerprints, observation structure and report on load. It derives the analysis projection when inspecting or comparing evidence. Plan binding recomputes static findings from the local input. Earlier evidence has no analysis and cannot satisfy additional controls.

## Reproduce

Use a trusted local build and public key. The following example assumes the working directory is the project root and runs entirely offline.

```sh
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 scripts/matrix_120.py
python3 scripts/test_analysis.py

set -- gate --plan examples/analysis/index_loss.json --policy ci/policy.json \
  --require-pg18 --require-schema-match --require-rollback \
  --pubkey keys/evidence-1.2.0.json
for pg in 16 17 18; do
  folder="analysis-recordings/docker$pg/index_loss"
  set -- "$@" "--pg$pg" "$folder/evidence.pcpe" \
    "--pin$pg" "$(cat "$folder/manifest.sha256")" "--sig$pg" "$folder/evidence.sig"
done
"$PCP_BIN" "$@" --max-risk 65
"$PCP_BIN" "$@" --max-risk 64
```

The first gate allows all three recorded versions. The second returns 1 with a max_risk finding. The fixture is a controlled example, not a policy recommendation for every workload. A native pass is diagnostic and always returns 3 at admission.

To run the ten-scenario sweep against a fresh disposable native test environment, place the matching PostgreSQL tools and trueup 0.8.2 on PATH. Review the synthetic fixture and each SQL file before execution. The output must be new.

```sh
mkdir -p runs
sh scripts/rehearse_analysis.sh 18 native-lab runs/fresh18
```

The same script accepts a local Docker image ID instead of native-lab. For the three archived Docker cases, use `ci/rehearse.sh` with the index_loss and additive plans, then the plan from `python3 -I ci/stage.py . runs/staged`. Use distinct output directories. The shipped signed matrix is a frozen validation set. Preserve its original pins.

## Scoring contract

The deterministic model `review/1` sums points and caps the result at 100. Each static rule counts at most once. Policy failure and its proximate cause can both contribute. This explicitly prioritizes known policy violations. It is a triage score, not a calibrated probability of outage. The recorded policy determines the score. The independent gate policy still has a separate veto.

| Observation | Points |
|---|---:|
| Destructive DDL | 35 |
| CONCURRENTLY or VACUUM in a transaction | 30 |
| Non-atomic prefix | 20 |
| Exclusive lock risk or insufficient planned samples | 10 each |
| Any scoped schema change | 5 |
| At least one removed scoped object | 15 |
| Missing comparable plan | 15 |
| Indexed scan replaced by a sequential scan on the same relation | 30 |
| Nonzero estimated cost at least doubled | 15 |
| Partial commit | 40 |
| Migration SQL error | 35 |
| Committed migration with no inverse trial | 10 |
| Inverse, expected schema or fresh restore schema check did not pass | 50 once |
| Recorded policy failure | 30 |
| Recorded inconclusive verdict | 25 |

Bands are low at 0–19, moderate at 20–49, high at 50–74 and critical at 75–100. The example workflow sets an inclusive ceiling of 49. Maintain this setting in the reviewed workflow. Calibrate against representative application workloads before enforcing it in production. A score is never sufficient to authorize a merge.

## Plans

The candidate is analyzed after the initial restore. The primary SELECT is planned on separate read-only probe connections before and after migration using `EXPLAIN (FORMAT JSON, COSTS TRUE)` with the same integer key 1. The inverse is also planned when supplied. There is no EXPLAIN ANALYZE execution. The application keeps a pre-order tree of operator type, depth, parallel awareness, hashed relation and index names, and join type. It stores estimated root rows and total cost in thousandths of planner units. It discards filters, output expressions and literal predicates.

The plan comparison checks ordered operators, independent of cost. Cost ratio uses floor(after × 10,000 / before), with 10,000 representing no change and a null result when the denominator is zero. The index heuristic detects a same-relation indexed access followed by a Seq Scan. It does not infer a latency regression from cost alone. It does not fully model bitmap scans, aliases, data skew, parameter-sensitive plans or extra workload queries. Measured p95 remains separate. The tree is limited to 256 nodes, depth 32 and 1 MiB of JSON. A missing plan blocks an enabled risk ceiling. Plan changes across versions are reported separately from schema differences.

## Catalog drift

Each snapshot maps a kind and SHA-256 identity to a SHA-256 definition hash. A sorted map gives the catalog digest. The source of truth is `crates/pcp-cli/src/catalog.sql`. The snapshot covers up to 4,096 public relations, views, materialized views, columns, constraints, indexes and non-internal triggers in aggregate. Column order excludes dropped slots. Nullability is represented using attnotnull on all three majors. PostgreSQL 18 also catalogs NOT NULL constraints, so the collector skips the redundant constraint rows.

The evidence projection lists added, removed and modified fingerprints. Set `expected_schema_sha256` in the reviewed plan to the expected final digest. A mismatch fails the original policy. Approve it from an independently reviewed reference run, never by automatically accepting a candidate. The separate `--require-schema-match` comparison requires agreement across versions for both baseline and candidate catalogs. Agreement between majors alone cannot detect the same unintended change everywhere.

Renames appear as removal and addition. Deparser changes between releases may cause conservative differences. Other schemas, privileges, role definitions, standalone sequences, routines, extensions, data outside the declared coverage and complete partition semantics are out of scope. Hashes minimize disclosure but do not anonymize guessable identifiers. Use synthetic fixtures only.

## Rollback

A plan may supply a nonempty `rollback` list of at most 16 SQL file names. See `examples/analysis/index_loss.json`. The loader incorporates the ordered file contents into the input digest after the forward inputs. One statement per file is executed in the supplied order in one transaction with bounded timeouts. No inverse is generated, reversed automatically or applied to a live production database.

After a committed forward run, the engine records the forward plan, migration journal, contracts and protected-row comparison before running the optional inverse. An independent connection checks the resulting schema, the original contracts and protected rows against the control database. A verified inverse requires successful execution, identical scoped catalog digest, passing original contracts and matching protected rows. A changed inverse plan is reported separately. A rollback SQL error, residual object or changed protected row cannot pass.

Forward failures skip the explicit inverse. The journal and independent recheck distinguish a restored transaction, committed prefix or unresolved recovery. A fresh dump restore into a separate database is checked in every completed run. A successful restore never upgrades an untested inverse to verified. Recovery time objectives, sequence positions, external side effects, concurrent production writers and point-in-time recovery are not certified.
