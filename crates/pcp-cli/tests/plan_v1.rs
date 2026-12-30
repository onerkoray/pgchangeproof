//! Exercise the same public CLI used by a CI job. These cases need no daemon.
use serde_json::{Value, json};
use std::{fs, path::Path, process::Command};
fn validate(mutate: impl FnOnce(&mut Value, &Path)) -> i32 {
    let tmp = tempfile::tempdir().unwrap();
    let src = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../examples/ledger");
    for item in fs::read_dir(src).unwrap() {
        let item = item.unwrap();
        fs::copy(item.path(), tmp.path().join(item.file_name())).unwrap();
    }
    let file = tmp.path().join("rollback.json");
    let mut plan: Value = serde_json::from_slice(&fs::read(&file).unwrap()).unwrap();
    mutate(&mut plan, tmp.path());
    fs::write(&file, serde_json::to_vec(&plan).unwrap()).unwrap();
    Command::new(env!("CARGO_BIN_EXE_pgchangeproof"))
        .args(["check", "--plan"])
        .arg(file)
        .output()
        .unwrap()
        .status
        .code()
        .unwrap()
}
#[test]
fn strict_mode_count_and_enum() {
    assert_eq!(validate(|_, _| {}), 0);
    assert_eq!(
        validate(|p, _| p["execution"]["modes"] = json!(["transaction"])),
        2
    );
    assert_eq!(
        validate(|p, _| p["execution"]["modes"][0] = json!("automatic")),
        2
    );
}
#[test]
fn version_cannot_silently_drop_boundaries() {
    assert_eq!(
        validate(|p, _| p["schema"] = json!("pgchangeproof.plan/0")),
        2
    );
    assert_eq!(
        validate(|p, _| {
            p.as_object_mut().unwrap().remove("execution");
        }),
        2
    );
}
#[test]
fn rejects_client_directives_and_explicit_transaction_control() {
    for sql in [
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "COPY t FROM STDIN",
        "SELECT 1\n  \\echo ignored",
    ] {
        assert_eq!(
            validate(|_, path| fs::write(path.join("increment.sql"), sql).unwrap()),
            2
        );
    }
}
#[test]
fn duplicate_contract_id_is_rejected() {
    assert_eq!(
        validate(|p, _| p["contracts"][1]["id"] = p["contracts"][0]["id"].clone()),
        2
    );
}
