//! Execute one extended-protocol statement per file, never retry a write.
use crate::check_cancel;
use anyhow::{Context, Result};
use pcp_spec::*;
use postgres::{Client, GenericClient};
use std::time::Instant;

fn statement(c: &mut impl GenericClient, sql: &str, step: &mut Step) -> Result<Option<Failure>> {
    check_cancel()?;
    let t = Instant::now();
    let result = c.execute(sql, &[]);
    step.elapsed_us = Some(t.elapsed().as_micros() as u64);
    match result {
        Ok(_) => Ok(None),
        Err(e) => {
            // A transport failure cannot prove rollback or commit.
            let sqlstate = e
                .code()
                .context("lost migration connection")?
                .code()
                .to_owned();
            step.state = StepState::Failed;
            Ok(Some(Failure {
                at: step.ordinal,
                phase: Phase::Statement,
                sqlstate,
            }))
        }
    }
}

pub fn execute(c: &mut Client, sql: &[String], execution: Execution) -> Result<Journal> {
    anyhow::ensure!(execution.valid(sql.len()));
    c.batch_execute(&format!("SET statement_timeout={}; SET lock_timeout={}; SET idle_in_transaction_session_timeout=15000",execution.statement_timeout_ms,execution.lock_timeout_ms))?;
    let mut steps: Vec<_> = (1..=sql.len())
        .map(|ordinal| Step {
            ordinal,
            state: StepState::Skipped,
            elapsed_us: None,
        })
        .collect();
    let mut failure = None;
    let mut i = 0;
    'all: while i < sql.len() {
        if execution.modes[i] == Mode::Autocommit {
            failure = statement(c, &sql[i], &mut steps[i])?;
            if failure.is_some() {
                break;
            }
            steps[i].state = StepState::Committed;
            i += 1;
            continue;
        }
        let start = i;
        let mut tx = c.transaction()?;
        while execution.modes.get(i) == Some(&Mode::Transaction) {
            failure = statement(&mut tx, &sql[i], &mut steps[i])?;
            if failure.is_some() {
                tx.rollback().context("rollback unconfirmed")?;
                for s in &mut steps[start..i] {
                    s.state = StepState::RolledBack
                }
                break 'all;
            }
            i += 1;
        }
        check_cancel()?;
        match tx.commit() {
            Ok(()) => {
                for s in &mut steps[start..i] {
                    s.state = StepState::Committed
                }
            }
            Err(e) => {
                let sqlstate = e.code().context("commit unconfirmed")?.code().to_owned();
                for s in &mut steps[start..i] {
                    s.state = StepState::RolledBack
                }
                failure = Some(Failure {
                    phase: Phase::Commit,
                    at: i,
                    sqlstate,
                });
                break;
            }
        }
    }
    Ok(Journal {
        execution,
        steps,
        failure,
        recheck: None,
    })
}
