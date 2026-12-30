## Summary

Describe what changed and why.

## Verification

- [ ] `cargo fmt --all --check`
- [ ] `cargo clippy --workspace --all-targets --offline --locked -- -D warnings`
- [ ] `python3 scripts/generate_sbom.py --check`
- [ ] `python3 scripts/preflight.py`
- [ ] If UI templates changed: `python3 scripts/test_v1_ui.py`

## Security & Compatibility Checklist

- [ ] `unsafe_code = "forbid"` preserved across all crates
- [ ] No raw SQL, credentials, connection strings, or driver errors printed
- [ ] No production `*.key` files committed
- [ ] Existing Linux guarantees (`O_NOFOLLOW`, `RENAME_NOREPLACE`, `0o600`, Docker isolation) intact
- [ ] Historical M1–M5 evidence replay remains passing
