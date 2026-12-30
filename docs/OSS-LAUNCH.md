# Public launch checklist

Preview 2 is available for evaluation with the original lab evidence. The following controls track production readiness. See the [hosted review](HOSTED-2.4.0.md) and [original lab results](VALIDATION-2.4.0.md).

- Review the exact repository export and all nested archives with the privacy scanner. Exclude lab binaries, signed snapshot inventories, private keys, build caches and old local history from the initial source commit.
- Reproduce the offline contracts and hosted Linux, Windows and Apple Silicon jobs. Exercise the Docker workers under the review policy on the intended runners.
- Protect the workflow definitions, default branch, merge queue and version tags. Validate check names with a trial pull request before enabling the disabled ruleset.
- Configure the production environment, reviewers, independent release signing account, evidence keyring and a secure reporting channel. Confirm production identity with an external trust anchor.
- Verify provenance and installation on each supported native system. Keep an approved rollback package. Do not present lab signatures or an unsigned site preview as a production release.
- Obtain release approval before publishing code, packages or pages.
