# Migration admission

The `migration.yml` workflow runs for pull requests, the merge queue and manual dispatch. The workflow selects the event base commit for the reviewed engine, fixtures, contract definitions and policy. Only numbered SQL from `changes/` is taken from the candidate. Use branch protection and a required workflow or externally governed checks to prevent changes to workflow definitions from authorizing themselves. The bundled branch ruleset is disabled.

## Repository variable

Create the Actions variable `TRUEUP_ARCHIVE_URL` before the first run. Set it to an HTTPS address that serves the trueup 0.8.2 archive for Linux x86-64. A private mirror works. The download step stops if the variable is empty, the address is not HTTPS or the SHA-256 digest differs from the value in `scripts/get-trueup.sh`. The variable is not a secret.

## Worker contract

The stage command accepts one to sixteen ordered, regular SQL files of at most 1 MiB each. The three Linux workers build from the lockfile, obtain trueup 0.8.2 from `TRUEUP_ARCHIVE_URL` and verify its pinned SHA-256. A PostgreSQL major-specific Docker image runs the same plan on a disposable, network-isolated worker with cgroup limits. A successful job uploads evidence even if the migration failed. Only the fan-in job can issue an allow decision.

Each receipt is tied to the repository, source, base, run, attempt, major, policy digest and archive hashes. The independent job output carries its receipt seal. The admission job checks all three upstream results, downloads each named artifact, verifies the exact file set and seal and calls `gate --require-pg18`. The summary and decision are archived after admission. Failed upstream jobs block before admission. Re-run the entire workflow to avoid mixing attempts.

| Evidence | Decision | CLI status |
|---|---|---|
| Three passing Docker records | Allow | 0 |
| Migration failure or breached policy | Block | 1 |
| Bad arguments or policy | Block | 2 |
| Missing trust, invalid binding, insufficient data or native-only pass | Block | 3 |

The workflow explicitly selects `PCP_MAX_RISK=49` and `PCP_REQUIRE_SCHEMA_MATCH=1`. A change must remain within the review ceiling, have comparable plans and have consistent scoped catalogs across the three database versions. The default staging template has no inverse. Only enable `PCP_REQUIRE_ROLLBACK=1` with independently reviewed inverse plans. An absent inverse blocks in that mode. The decision JSON includes risk factors and comparison flags. The job summary displays each version, score, plan change, catalog count and rollback result.

Both the recorded policy and the independently supplied policy have veto power. The pull request workflow uses artifact integrity and separate receipt seals without access to production signing keys. A separate trusted producer may configure `PCP_SIGN_KEY` for sealing and `PCP_SIGN_PUBKEY` for admission. Signed handoffs require the same active signer on all receipts. Never expose those secrets to a candidate checkout. GitHub build provenance is separate from evidence signatures.

## Reproduce

```sh
python3 -I ci/stage.py . runs/staged
export PCP_BIN="$PWD/bin/pgchangeproof"
python3 scripts/matrix_200.py
python3 scripts/matrix_210.py
python3 scripts/matrix_230.py
python3 scripts/matrix_240.py
python3 scripts/failover_review.py
python3 scripts/test_failover.py
python3 -I scripts/partition_review.py
python3 -I scripts/test_partition.py
python3 -I scripts/ha_review.py
python3 -I scripts/test_ha.py
python3 scripts/test_qualification.py
```

For a fresh live run, install the matching PostgreSQL server, client and trueup on a disposable Linux host, then run the following for each supported major with a fresh output directory.

```sh
image=$(bash scripts/build-worker.sh 18)
sh ci/rehearse.sh 18 "$image" runs/staged/plan.json runs/pg18
docker image rm "$image"
```

The lab replay uses `act` with a temporary repository, synthetic events and a local artifact server. Set `ACT_BIN` to the executable and `ACTION_SOURCES` to a directory containing upload-artifact and download-artifact checkouts at the pinned revisions. Run `python3 scripts/test_actions.py` from the extracted lab directory. The harness verifies action entrypoint digests, substitutes local checkout and previously measured Docker evidence and preserves the actual admission, upload and download steps. Hosted permissions, tag protection and identity issuance require separate GitHub validation.

## 1.3.0 performance coverage

The offline workflow verifies the signed calibration matrix and the cost threshold tests. The tests include all three Docker majors and an earlier inconclusive PG17 observation. The default staged live workflow still uses the original estimate-only probe. To deploy measured workloads in a separate CI gate, use a trusted version 2 workload with profile_keys, a matching independent review policy and the optional max-profile-cost-bps ceiling. The calibration command never replaces the admission gate.

## Signed handoff

The live gate also enables `PCP_REQUIRE_CURRENT=1`. The gate refuses earlier engine versions in this mode. Historical replay remains available without it. The admission step writes `allow` and `decision_sha256` to the GitHub output channel. Require the job to succeed and allow to equal true. Treat missing outputs as a block. Admission cannot approve a pipeline with any failed producer.

The canonical delivery/2 receipt binds the event context, manifest and archive digests, reviewed policy digest, selected controls and signed mode. A job output carries the SHA-256 of the exact receipt bytes independently of the uploaded artifact. In the default workflow these seals identify a handoff within the workflow. They do not prove a signing identity.

For a trusted external producer, configure the following values on isolated hosts. Do not put signing keys on a pull request runner.

| Setting | Producer | Admission |
|---|---|---|
| PCP_REQUIRE_SIGNATURES | 1 | 1 |
| PCP_REQUIRE_18 | 1 | 1 |
| PCP_REQUIRE_CURRENT | 1 | 1 |
| PCP_REQUIRE_SCHEMA_MATCH | 1 | 1 |
| PCP_MAX_RISK | 49 | 49 |
| PCP_SIGN_KEY | External private key file | Unset |
| PCP_SIGN_PUBKEY | Unset | Independently trusted public key or keyring |

Pass identical event context and policy on both ends. For profiled plans, optionally pass the same PCP_MAX_PROFILE_COST_BPS ceiling on each side. The signed directory must contain exactly evidence.pcpe, manifest.sha256, evidence.sig, receipt.json and receipt.sig. The first signature binds the evidence and pin. The second binds the complete receipt. Admission checks the active producer identity across all versions. Rotate the key between full attempts.

## Local release workflow simulation

Run `python3 scripts/test_release_actions.py` with the same act environment described above. This harness retains the matrix, artifact actions, actual qualification command and its exit status. It uses real Docker receipts and three small transport fixtures in place of the native builds. It removes the privileged provenance job. One case substitutes a valid receipt from a different PostgreSQL 18 plan. No qualification ZIP may be emitted for that case. See [local release results](release-actions-240.txt).

## Event identity

The migration workflow sets PCP_EVENT_BOUND to 1 on the workers and the final job. A PR receipt preserves the PR number and source head alongside the tested merge commit. They can be different. A merge_group event must use checks_requested and the group head must equal the tested commit. The base and repository must match in both cases. A workflow_dispatch run is evaluated at its own commit. No actor data is added.

The verifier reconstructs this context separately from the three receipts. A missing or mismatched event blocks the gate. A manual run cannot substitute for a missing PR check. The required job remains PgChangeProof merge gate. The example ruleset is disabled until installed and reviewed. Its queue timeout is 60 minutes to cover a 25-minute worker phase and a 15-minute verification phase with scheduling margin.

## Hosted rollout checklist

1. Set `TRUEUP_ARCHIVE_URL`. Merge the reviewed scripts and workflows into the protected base through the normal release process. Protect workflow files and the CI directory. Configure a trusted required workflow or independently governed check source. Keep job permissions read-only on candidate runs.
2. Review ci/github-ruleset.json and the repository's branch, queue and required-check settings. Confirm support for merge queues and check the job name in an actual PR. Activate enforcement only after a successful rehearsal.
3. In a staging repository, open a safe PR and verify the reported head, base and tested SHA. Push a constraint-first revision and confirm that admission fails. Check the three evidence artifacts, decision artifact and gate summary.
4. Restore the safe change, enqueue it and compare the group head to the newly tested commit. Repeat with an incompatible change and confirm the queue removes the failed group. Test a retry and a missing worker. Retain the run ID, attempt and independently trusted digest for each complete decision.
5. Use the [history collector](HISTORY.md) outside the PR runner to aggregate authenticated decisions. Roll back by pausing queue submissions and reverting the workflow change through the protected branch process. Preserve the existing gate until its replacement is verified.

The local act suite exercises both passing and failing events. It substitutes local checkouts and recordings. GitHub branch protection, actual queue scheduling and hosted identities require a separate live rollout.

## Durability replay

The offline workflow verifies the signed 30-minute series, independent WAL occupancy traces, set binding and negative controls. It requires no live cluster or signing key. Run fresh experiments only on isolated lab machines using the [durability protocol](ENDURANCE.md). These results do not feed the merge gate.

## Daily evidence

The offline workflow replays a complete signed daily profile. It runs negative tests against separate short receipts. A pull request never starts the day-long experiment and receives no signing credential. Schedule a fresh campaign on private Linux infrastructure following the [recovery guide](RECOVERY.md). Authenticate the lab key and review the signed evidence before replacing any recorded set. The native lab cannot grant merge approval.
