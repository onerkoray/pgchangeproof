//! Redacted observations. Labels, SQL expressions and plan predicates never enter evidence.
use crate::Diff;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Catalog {
    pub digest: String,
    pub objects: BTreeMap<String, String>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct PlanShape {
    pub nodes: Vec<Operator>,
    pub total_cost_milli: u64,
    pub rows: u64,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Operator {
    pub depth: u8,
    pub kind: String,
    pub parallel: bool,
    pub relation: Option<String>,
    pub index: Option<String>,
    pub join: Option<String>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Inverse {
    pub steps: usize,
    pub sqlstate: Option<String>,
    pub schema_sha256: String,
    pub protected_rows: Option<Diff>,
    pub assertions: Vec<Option<bool>>,
    pub plan: Option<PlanShape>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Analysis {
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub profiles: Vec<Profile>,
    pub before: Catalog,
    pub after: Catalog,
    pub restored_schema_sha256: String,
    pub expected_schema_sha256: Option<String>,
    pub plan_before: Option<PlanShape>,
    pub plan_after: Option<PlanShape>,
    pub inverse: Option<Inverse>,
    pub static_rules: Vec<String>,
}

/// Parameter values and predicates stay outside the archive.
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Profile {
    pub probe: String,
    pub slot: usize,
    pub before: Option<MeasuredPlan>,
    pub after: Option<MeasuredPlan>,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MeasuredPlan {
    pub shape: PlanShape,
    pub counters: Vec<NodeCounters>,
}
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NodeCounters {
    pub estimate: u64,
    pub actual_milli: u64,
    pub loops: u64,
    pub shared_hits: u64,
    pub shared_reads: u64,
    pub temp_written: u64,
    pub workers: u64,
}
