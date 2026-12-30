//! A journal records observable database outcomes. No SQL or error message is stored.
use crate::Diff;
use serde::{Deserialize, Serialize};
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    Transaction,
    Autocommit,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Execution {
    pub modes: Vec<Mode>,
    pub statement_timeout_ms: u32,
    pub lock_timeout_ms: u32,
}
impl Execution {
    pub fn atomic(n: usize) -> Self {
        Self {
            modes: vec![Mode::Transaction; n],
            statement_timeout_ms: 8000,
            lock_timeout_ms: 3000,
        }
    }
    pub fn valid(&self, n: usize) -> bool {
        (1..=16).contains(&n)
            && self.modes.len() == n
            && (50..=60000).contains(&self.statement_timeout_ms)
            && (1..self.statement_timeout_ms).contains(&self.lock_timeout_ms)
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum StepState {
    Committed,
    RolledBack,
    Failed,
    Skipped,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Step {
    pub ordinal: usize,
    pub state: StepState,
    pub elapsed_us: Option<u64>,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Phase {
    Statement,
    Commit,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Failure {
    pub phase: Phase,
    pub at: usize,
    pub sqlstate: String,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Recheck {
    pub assertions: Vec<Option<bool>>,
    pub protected_rows: Option<Diff>,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Journal {
    pub execution: Execution,
    pub steps: Vec<Step>,
    pub failure: Option<Failure>,
    pub recheck: Option<Recheck>,
}
impl Journal {
    pub fn code(&self) -> Option<&str> {
        self.failure.as_ref().map(|f| f.sqlstate.as_str())
    }
    pub fn committed(&self) -> usize {
        self.steps
            .iter()
            .take_while(|s| s.state == StepState::Committed)
            .count()
    }
    pub fn outcome(&self) -> &'static str {
        match &self.failure {
            None => "committed",
            Some(_) if self.committed() > 0 => "partial",
            Some(f)
                if self.execution.modes.get(f.at.saturating_sub(1)) == Some(&Mode::Transaction) =>
            {
                "rolled_back"
            }
            Some(_) => "failed_autocommit",
        }
    }
    // Derive the only legal history from the transaction boundaries and failure location.
    pub fn valid(&self, code: Option<&str>, contracts: usize) -> bool {
        let n = self.steps.len();
        if !self.execution.valid(n) || self.code() != code {
            return false;
        }
        let modes = &self.execution.modes;
        let (at, start, failed) = if let Some(f) = &self.failure {
            if !(1..=n).contains(&f.at)
                || f.sqlstate.len() != 5
                || !f
                    .sqlstate
                    .bytes()
                    .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit())
                || self
                    .recheck
                    .as_ref()
                    .is_none_or(|x| x.assertions.len() != contracts)
            {
                return false;
            }
            let idx = f.at - 1;
            if f.phase == Phase::Commit
                && (modes[idx] != Mode::Transaction
                    || modes.get(idx + 1) == Some(&Mode::Transaction))
            {
                return false;
            }
            let mut first = idx;
            if modes[idx] == Mode::Transaction {
                while first > 0 && modes[first - 1] == Mode::Transaction {
                    first -= 1;
                }
            }
            (f.at, first, f.phase == Phase::Statement)
        } else {
            if self.recheck.is_some() {
                return false;
            }
            (n, n, false)
        };
        self.steps.iter().enumerate().all(|(i, s)| {
            let expected = if i >= at {
                StepState::Skipped
            } else if i < start {
                StepState::Committed
            } else if i + 1 == at && failed {
                StepState::Failed
            } else {
                StepState::RolledBack
            };
            s.ordinal == i + 1 && s.state == expected && s.elapsed_us.is_some() == (i < at)
        })
    }
}
