# Support matrix

## Database versions

| PostgreSQL | Rehearsal | Admission gate | Endurance | Compound failover |
| --- | --- | --- | --- | --- |
| 16 | Docker and native | Required | Tested | Tested |
| 17 | Docker and native | Required | Tested | Tested |
| 18 | Docker and native | Required | Tested | Tested |

Other major versions are rejected. The recorded patch versions are listed in the [validation report](VALIDATION-2.4.0.md).

## Platforms

| Platform | Offline commands | Live Docker rehearsal | Status across preview and hosted tests |
| --- | --- | --- | --- |
| Linux x86-64, GNU | Yes | Yes, with cgroup v2 | Built and tested |
| Linux x86-64, musl | Yes | Not packaged | Built and tested offline |
| Windows x86-64, GNU | Yes | No | Cross-compiled. Offline commands tested under Wine |
| Windows x86-64, MSVC | Yes | No | [Hosted tests and packaging passed](HOSTED-2.4.0.md) |
| macOS on Apple silicon | Yes | No | [Hosted tests and packaging passed](HOSTED-2.4.0.md) |

Live commands need PostgreSQL server and client tools of the same patch version. The Python tools need Python 3.11 or later and no additional packages. Building from source needs Rust 1.89.

## Upgrade, rollback and removal

Install every release with its signed package and a verifier that you already trust. The installer checks the complete package before it replaces one executable. A failed check leaves the existing executable in place.

1. **Upgrade.** Keep the signed directory of the current release. Install the new release to the same prefix.
2. **Roll back.** Install the earlier signed directory to the same prefix. Keep its signing key active in your keyring until you no longer need the rollback.
3. **Remove.** Delete the `pgchangeproof` executable from the prefix. The installer creates no service, registry entry or configuration file. Docker rehearsals keep private lease files in `~/.pgchangeproof-m1`. Run `pgchangeproof cleanup` before you delete that directory.

Evidence from earlier releases stays readable. A live gate with `--require-current-engine` accepts only evidence from the installed version, so repeat the rehearsal after an upgrade.

## Compatibility

Published evidence, signature and keyring formats keep their schema number. A change to a format gets a new number. New commands can be added in a minor release. Commands marked as diagnostic never approve a migration.
