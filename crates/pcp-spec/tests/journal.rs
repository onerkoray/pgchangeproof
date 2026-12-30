use pcp_spec::{Execution, Failure, Journal, Mode::*, Phase, Recheck, Step, StepState::*};

fn sample() -> Journal {
    Journal {
        execution: Execution {
            modes: vec![Autocommit, Transaction, Transaction, Autocommit],
            ..Execution::atomic(4)
        },
        steps: [Committed, RolledBack, Failed, Skipped]
            .into_iter()
            .enumerate()
            .map(|(i, state)| Step {
                ordinal: i + 1,
                state,
                elapsed_us: (i < 3).then_some(40),
            })
            .collect(),
        failure: Some(Failure {
            at: 3,
            phase: Phase::Statement,
            sqlstate: "23502".to_owned(),
        }),
        recheck: Some(Recheck {
            assertions: vec![Some(false), Some(true)],
            protected_rows: None,
        }),
    }
}
#[test]
fn preserves_committed_prefix() {
    let j = sample();
    assert!(j.valid(Some("23502"), 2));
    assert_eq!(j.committed(), 1);
    assert_eq!(j.outcome(), "partial");
}
#[test]
fn commit_rejection_never_fabricates_a_statement_error() {
    let mut j = sample();
    j.failure.as_mut().unwrap().phase = Phase::Commit;
    assert!(!j.valid(Some("23502"), 2));
    j.steps[2].state = RolledBack;
    assert!(j.valid(Some("23502"), 2));
    j.execution.modes[3] = Transaction;
    assert!(!j.valid(Some("23502"), 2));
}
#[test]
fn only_one_legal_statement_history() {
    for n in 0..256 {
        let mut j = sample();
        for (i, s) in j.steps.iter_mut().enumerate() {
            s.state = [Committed, RolledBack, Failed, Skipped][(n >> (2 * i)) & 3];
        }
        assert_eq!(j.valid(Some("23502"), 2), n == 228);
    }
}
#[test]
fn mandatory_failure_snapshot_and_sqlstate() {
    let mut j = sample();
    assert!(!j.valid(None, 2));
    assert!(!j.valid(Some("23505"), 2));
    assert!(!j.valid(Some("23502"), 3));
    j.recheck = None;
    assert!(!j.valid(Some("23502"), 2));
}
#[test]
fn rejects_out_of_bounds_and_skipped_timing() {
    for at in [0, 5, usize::MAX] {
        let mut j = sample();
        j.failure.as_mut().unwrap().at = at;
        assert!(!j.valid(Some("23502"), 2));
    }
    let mut j = sample();
    j.steps[3].elapsed_us = Some(10);
    assert!(!j.valid(Some("23502"), 2));
}
#[test]
fn autocommit_error_does_not_imply_rollback() {
    let mut j = sample();
    j.execution.modes = vec![Autocommit];
    j.steps.truncate(1);
    j.steps[0].state = Failed;
    j.failure.as_mut().unwrap().at = 1;
    assert!(j.valid(Some("23502"), 2));
    assert_eq!(j.outcome(), "failed_autocommit");
}
#[test]
fn policy_rejects_impossible_timeouts() {
    let mut e = Execution::atomic(1);
    assert!(e.valid(1));
    assert!(!e.valid(2));
    e.lock_timeout_ms = e.statement_timeout_ms;
    assert!(!e.valid(1));
    e.lock_timeout_ms = 0;
    assert!(!e.valid(1));
    assert!(!Execution::atomic(17).valid(17));
}
