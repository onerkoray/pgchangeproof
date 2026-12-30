# Contributing

Use a synthetic fixture for every change. Describe the expected gate outcome and include a regression test. Keep source, interfaces and documentation in English. Never commit signing secrets, user paths, database dumps, account details or raw logs from a workstation.

Run `cargo fmt --all --check`, Clippy with warnings denied and the preflight suite in the README. Preserve all historical evidence pins. Regenerate both SBOMs after dependency changes. For UI changes rebuild the offline application and run `scripts/test_v1_ui.py`. For changes to admission, exercise all three PostgreSQL majors. Every external workflow action needs a full commit pin and each checkout must disable credential persistence.
