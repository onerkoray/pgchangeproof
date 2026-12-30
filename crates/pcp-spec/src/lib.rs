//! Versioned plans and observational evidence.
mod analysis;
pub use analysis::*;
mod workload;
pub use workload::*;
pub const ADVANCED: &str = "pgchangeproof.observations/2";
mod migration;
pub use migration::*;
pub const CURRENT: &str = "pgchangeproof.observations/1";
use serde::{Deserialize, Serialize};
pub const FORMAT: &str = "pgchangeproof.observations/0";
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    pub max_wait_ms: u32,
    pub max_post_p95_us: u32,
    pub min_samples: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_regression_bps: Option<u32>,
}
impl Policy {
    pub fn valid(&self) -> bool {
        (1..=60000).contains(&self.max_wait_ms)
            && self.max_post_p95_us > 0
            && (100..=10000).contains(&self.min_samples)
    }
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rollback: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub expected_schema_sha256: Option<String>,
    pub schema: String,
    pub fixture: String,
    pub migration: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub execution: Option<Execution>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workload: Option<Workload>,
    pub contracts: Vec<Contract>,
    pub probe: String,
    pub table: String,
    pub columns: Vec<String>,
    pub samples: u32,
    pub keys: u32,
    pub policy: Policy,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Contract {
    pub id: String,
    pub file: String,
    #[serde(default)]
    pub after_file: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub expected: Option<Scalar>,
}
#[derive(Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Diff {
    pub compared: bool,
    pub same_columns: bool,
    pub changed: u64,
    pub missing: u64,
    pub added: u64,
    pub source_rows: u64,
    pub target_rows: u64,
}
#[derive(Debug, Default, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Window {
    pub us: Vec<u64>,
    pub errors: u32,
    pub truncated: bool,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Check {
    pub id: String,
    pub before: Option<bool>,
    pub after: Option<bool>,
    pub restored: Option<bool>,
}
#[derive(Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Locks {
    pub polls: u32,
    pub max_gap_us: u64,
    pub max_wait_us: u64,
    pub blocked_polls: u32,
    pub unknown: bool,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Evidence {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub analysis: Option<Analysis>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub runtime: Option<Runtime>,
    pub schema: String,
    pub engine: String,
    pub postgres: String,
    pub trueup: String,
    pub input_sha256: String,
    pub dump_sha256: String,
    pub policy: Policy,
    pub samples: u32,
    pub migration_sqlstate: Option<String>,
    pub migration_us: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub journal: Option<Journal>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workload: Option<LoadEvidence>,
    pub contracts: Vec<Check>,
    pub baseline: Window,
    pub during: Window,
    pub post: Window,
    pub locks: Locks,
    pub delta: Option<Diff>,
    pub restoration: Diff,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Pass,
    Fail,
    Inconclusive,
}
impl Status {
    pub fn exit(self) -> u8 {
        match self {
            Self::Pass => 0,
            Self::Fail => 1,
            Self::Inconclusive => 3,
        }
    }
}
#[derive(Debug, Serialize, Deserialize)]
pub struct Finding {
    pub rule: String,
    pub status: Status,
    pub detail: String,
}
#[derive(Debug, Serialize, Deserialize)]
pub struct Report {
    pub schema: String,
    pub verdict: Status,
    pub policy: Policy,
    pub checks: Vec<Finding>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Runtime {
    pub run_id: String,
    pub image_id: String,
    pub cpu_millis: u32,
    pub memory_mib: u32,
    pub pids: u32,
    pub tmp_mib: u32,
    pub deadline_s: u32,
    pub cgroup_cpu: String,
    pub cgroup_memory: u64,
    pub cgroup_pids: u32,
    pub network: String,
    pub read_only: bool,
    pub cleanup_confirmed: bool,
}

/// Engine releases that write journaled evidence, oldest first. The last entry is this release.
pub const ENGINES: [&str; 20] = [
    "0.3.0-m3",
    "0.4.0-m4",
    "0.5.0-m5",
    "0.6.0-m6",
    "1.0.0",
    "1.0.1",
    "1.1.0",
    "1.2.0",
    "1.3.0",
    "1.4.0",
    "1.5.0",
    "1.6.0",
    "1.7.0",
    "1.8.0",
    "1.9.0",
    "2.0.0",
    "2.1.0",
    "2.2.0",
    "2.3.0",
    env!("CARGO_PKG_VERSION"),
];

/// True when `engine` is a known release at or after `since`. Unknown names are always rejected.
pub fn known_engine(engine: &str, since: &str) -> bool {
    let rank = |name: &str| ENGINES.iter().position(|v| *v == name);
    matches!((rank(engine), rank(since)), (Some(a), Some(b)) if a >= b)
}

#[cfg(test)]
mod engine_tests {
    use super::*;
    #[test]
    fn engine_order_is_closed_and_unique() {
        let distinct: std::collections::BTreeSet<_> = ENGINES.iter().collect();
        assert_eq!(distinct.len(), ENGINES.len());
        assert_eq!(ENGINES.last(), Some(&env!("CARGO_PKG_VERSION")));
        assert!(known_engine("2.3.0", "1.2.0") && known_engine("1.2.0", "1.2.0"));
        for (engine, since) in [
            ("1.1.0", "1.2.0"),
            ("9.9.9", "1.2.0"),
            ("", "1.2.0"),
            (env!("CARGO_PKG_VERSION"), "9.9.9"),
        ] {
            assert!(!known_engine(engine, since));
        }
    }
}
