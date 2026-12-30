# Withdrawal and incident response

Use this procedure when a published release, a signing key or a rehearsal result can no longer be trusted. Assign the roles before the first public release.

## Decide the severity

| Situation | First action |
| --- | --- |
| A release or evidence private key may be exposed | Revoke the key and stop signing |
| A published package differs from its approved digest | Withdraw the package |
| The gate allowed a migration that it should have blocked | Pause the merge queue |
| A defect affects results without approving a bad change | Mark the release as affected and plan a fix |

## Contain

1. **Stop new approvals.** Disable the production environment and pause the merge queue. Do not delete the affected artifacts.
2. **Revoke the key.** Rebuild the keyring with `pgchangeproof keyring --revoke KEY_ID` and distribute it through the usual trusted channel. Prepare a new authority policy that lists the same key ID with `--revoke`.
3. **Withdraw the package.** Mark the release as withdrawn and remove its download links. Publish the affected version, target and SHA-256 digests. Never replace a file under an existing version.
4. **Roll back.** Ask users to install the previous signed release. If its signer is also affected, publish a new release signed with a new key.

An offline verifier cannot learn about a revocation by itself. Every verifier needs the updated keyring.

## Investigate

Keep the approval record, authority policy, candidate, qualification archive, provenance bundle and workflow run ID. Verify each digest again on a clean machine. List every release and every receipt that the affected key signed. Remove credentials, connection strings and personal data before you share a log.

## Recover

1. Fix the cause and add a test that fails without the fix.
2. Create new keys on the affected station. Never reuse a revoked identity.
3. Build a new version from a reviewed commit and repeat the full qualification, including the daily campaign.
4. Obtain a new approval. An earlier approval remains bound to the withdrawn package.
5. Publish a short report with the impact, the affected versions, the fixed version and the actions that users must take.

## Practice

Run the custody drill at least once before the first release and after every change to the signing process.

```sh
sudo python3 -B scripts/station_drill.py --binary "$PCP_BIN" > drill.json
```

The drill uses disposable keys, a separate account for each role and a signer without a network interface. It covers approval, offline signing, installation, rotation, revocation, rollback and refusals. It runs on one machine and simulates GitHub provenance. A successful drill does not authorize a release. Report private vulnerabilities as described in the [security policy](SECURITY.md).
