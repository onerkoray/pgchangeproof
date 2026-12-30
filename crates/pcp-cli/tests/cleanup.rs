//! Fast Linux regression tests. A fake CLI exercises ownership and failure paths.
//! Real daemon tests are in scripts/lifecycle.sh.
use std::process::Command;
#[cfg(unix)]
use std::{fs, os::unix::fs::PermissionsExt};
#[cfg(unix)]
#[test]
fn sweeping_is_scoped_and_retryable() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path();
    let journal = root.join(".pgchangeproof-m1");
    fs::create_dir(&journal).unwrap();
    fs::set_permissions(&journal, fs::Permissions::from_mode(0o700)).unwrap();
    let id = "a".repeat(32);
    let cid = "b".repeat(64);
    let record = journal.join(&id);
    let tool = root.join("docker");
    let invoke = || {
        Command::new(env!("CARGO_BIN_EXE_pgchangeproof"))
            .env("HOME", root)
            .env("PATH", root)
            .arg("cleanup")
            .output()
            .unwrap()
            .status
            .code()
            .unwrap()
    };
    fs::write(&record, &cid).unwrap();
    assert_eq!(invoke(), 4);
    assert!(record.exists());
    let fake = |body: &str| {
        fs::write(&tool, format!("#!/bin/sh\nshift 2\n{body}\n")).unwrap();
        fs::set_permissions(&tool, fs::Permissions::from_mode(0o700)).unwrap()
    };
    fake(&format!(
        "if [ \"$1\" = ps ];then echo {};else echo wrong > '{}/called'; fi",
        "d".repeat(64),
        root.display()
    ));
    assert_eq!(invoke(), 4);
    assert!(!root.join("called").exists());
    assert!(record.exists());
    let lease = fs::File::open(&record).unwrap();
    lease.lock().unwrap();
    assert_eq!(invoke(), 0);
    assert!(record.exists());
    drop(lease);
    fake("exit 0");
    assert_eq!(invoke(), 0);
    assert!(!record.exists());
    assert_eq!(invoke(), 0);
}
#[test]
fn missing_docker_never_falls_back_to_native() {
    let tmp = tempfile::tempdir().unwrap();
    let status = Command::new(env!("CARGO_BIN_EXE_pgchangeproof"))
        .env("HOME", tmp.path())
        .env("PATH", tmp.path())
        .args([
            "docker",
            "--image",
            &format!("sha256:{}", "b".repeat(64)),
            "--pg",
            "16",
            "--plan",
            "../../examples/ledger/safe.json",
            "--out",
        ])
        .arg(tmp.path().join("out"))
        .output()
        .unwrap();
    assert_eq!(status.status.code(), Some(4));
    assert!(!tmp.path().join("out").exists());
}
