# Project history

Use a dedicated collector to keep a cross-project history on a trusted machine. Each snapshot holds up to 1,000 decisions in collection order. Keep the original decision artifacts and signed evidence in your retention system. History is a review aid. It has no input to the merge gate.

## Obtain a trusted decision

Take decision.json from the pcp-decision artifact for a reviewed workflow run and attempt. Confirm the repository, event, tested SHA, workflow revision and required check independently. Obtain the decision SHA-256 from that run's trusted gate output or summary. A checksum supplied by the same untrusted download cannot establish origin.

Use a Linux collector, a separate external Ed25519 history key and a trusted PgChangeProof verifier. Distribute the collector public key over an authenticated channel. Keep a private mapping of neutral project aliases and approved repositories. Select short lowercase aliases without personal identifiers.

## Create the first snapshot

```sh
python3 -I scripts/history.py append \
  --project orders --repository "$SOURCE_REPO" \
  --decision "$DECISION" --sha256 "$PIN" \
  --key "$HISTORY_KEY" --pubkey "$HISTORY_PUBLIC" \
  --verifier "$TRUSTED_CLI" --out snapshot-001
```

Retain the returned SHA-256 separately. Publish this pin to the operators who need freshness checks. The output directory contains history.json and history.json.sig.

## Extend across projects

```sh
python3 -I scripts/history.py append \
  --project catalog --repository "$SECOND_REPO" \
  --decision "$NEXT_DECISION" --sha256 "$NEXT_PIN" \
  --previous snapshot-001 --previous-sha256 "$PREVIOUS_PIN" \
  --key "$HISTORY_KEY" --pubkey "$HISTORY_PUBLIC" \
  --verifier "$TRUSTED_CLI" --out snapshot-002
```

The collector verifies the prior signature and pin, enforces one repository per alias and one alias per repository, and requires increasing numeric run ID and attempt pairs per project. Collect runs in that order. Out-of-order completions must be reconciled before appending. Duplicate decision digests and existing destinations are rejected. The revision chain depends on the operator retaining the latest trusted pin. Use a single writer to avoid competing branches. Start a new series for a new key or when the limit is reached.

## Verify and display

```sh
python3 -I scripts/history.py verify --snapshot snapshot-002 \
  --sha256 "$CURRENT_PIN" --pubkey "$HISTORY_PUBLIC" \
  --verifier "$TRUSTED_CLI"
```

Open Dashboard, select Projects & history and expand Open a signed history snapshot. Select the JSON, detached signature and independently trusted collector public key. Verify and open replaces the in-memory sample projects only on success. Compare the displayed SHA-256 with the latest trusted pin. A prior snapshot can still have a valid signature. Restore lab data clears the imported files.

## What a row means

Each row includes a project alias, repository digest, run and attempt, event, decision and migration digests, policy digest, gate verdict, and ordered scores and states for PostgreSQL 16, 17 and 18. A digest is a pseudonym. A known repository or change may still be recognizable. The collector omits raw SQL, identities, commit references, local paths and full repository names.

Peak risk is the maximum of the three scores. A comparison uses the preceding run of that project, including entries hidden by filters. A changed policy or input may explain a difference. The highest score alone cannot reproduce the merge decision. The two built-in demonstration projects group lab workload families. They do not represent deployed repositories.

## Trust boundaries

The collector checks decision structure, major order, receipt bindings, risk bounds, pin and repository. It does not re-run the gate or attest GitHub identity. Missing artifacts and structurally invalid decisions stop collection. Ordinary PR and merge group jobs never receive private keys. Do not use a release key for the collector. Use the dedicated approval and signing policy for production artifacts.
