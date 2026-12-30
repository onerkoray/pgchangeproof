use std::{path::Path, process::Command};
fn cli(args: &[&str]) -> i32 {
    Command::new(env!("CARGO_BIN_EXE_pgchangeproof"))
        .current_dir(Path::new(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(args)
        .output()
        .unwrap()
        .status
        .code()
        .unwrap()
}
#[test]
fn two_engine_bundles() {
    for prefix in ["evidence", "evidence16"] {
        let file = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../..")
            .join(prefix)
            .join("pins.json");
        let pins: serde_json::Value =
            serde_json::from_slice(&std::fs::read(file).unwrap()).unwrap();
        for id in ["safe", "invalid", "incomplete", "drift", "blocked"] {
            assert_eq!(
                cli(&[
                    "verify",
                    "--bundle",
                    &format!("{prefix}/{id}"),
                    "--sha256",
                    pins[id].as_str().unwrap()
                ]),
                0
            )
        }
    }
}
#[test]
fn policy_replay() {
    for (case, policy, code) in [
        ("safe", "more-samples", 3),
        ("blocked", "tolerant", 0),
        ("drift", "tolerant", 1),
    ] {
        assert_eq!(
            cli(&[
                "judge",
                "--bundle",
                &format!("evidence/{case}"),
                "--policy",
                &format!("examples/ledger/{policy}.json")
            ]),
            code
        );
    }
}
#[test]
fn wrong_pin_rejected() {
    assert_eq!(
        cli(&["verify", "--bundle", "evidence/safe", "--sha256", "invalid"]),
        3
    )
}
#[test]
fn no_overwrite() {
    assert_eq!(
        cli(&[
            "run",
            "--plan",
            "examples/ledger/safe.json",
            "--out",
            "evidence/safe"
        ]),
        2
    )
}
