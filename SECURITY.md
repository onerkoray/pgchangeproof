# Security Policy

## Supported Versions

| Version | Status |
|---|---|
| `2.4.0` | Public preview 2 (current) |
| `2.3.0` and earlier | Historical milestones. Evidence replay remains supported |

## Reporting a Vulnerability

**Do not open a public issue for security vulnerabilities.** Do not attach live database dumps, credentials, connection strings, or production SQL logs.

Use [GitHub Private Vulnerability Reporting](https://github.com/onerkoray/pgchangeproof/security/advisories/new). Include the following details.
- Affected command or crate (`pcp-cli`, `pcp-evidence`, `pcp-sign`, `pcp-policy`, `pcp-spec`, or CI scripts)
- PgChangeProof version (`pgchangeproof --version`) and host OS
- Minimal reproduction using synthetic data only
- Expected vs. actual exit code / integrity outcome

## Security Model Summary

- **Memory safety**: `unsafe_code = "forbid"` across the entire Rust workspace.
- **Cryptographic identity**: Ed25519 signing (`pcp-sign`) with strict RFC 8032 verification, `Zeroizing` secret buffers, `0o600` Unix secret key permissions, and canonical domain-separated `evidence` vs. `artifact` envelopes.
- **Evidence integrity**: Bounded `PCPEV01` frame transport (`pcp-evidence`) with symlink rejection (`O_NOFOLLOW` on Unix) and atomic no-overwrite publication (`RENAME_NOREPLACE` on Unix, `CREATE_NEW` / `create_dir` on Windows).
- **CI isolation**: Untrusted PR SQL is staged under `python3 -I` against target-branch contracts and policy; merge admission requires PostgreSQL 16, 17 and 18 Docker evidence.

For key exposure or a withdrawn package see [docs/INCIDENT.md](docs/INCIDENT.md). See [docs/SECURITY.md](docs/SECURITY.md) for the full technical specification.

The historical demo public key is for fixture replay only. Its private half was distributed in 1.0.0 and is excluded from later versions. Trust neither that key nor the local test keys as production identities.
