//! Bounded PostgreSQL plan and catalog fingerprints. Raw database text stays in memory.
use crate::{experiment::Inputs, hash};
use anyhow::{Context, Result, ensure};
use pcp_spec::*;
use postgres::{
    Client,
    types::{FromSql, Type},
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

fn fingerprint(obj: &BTreeMap<String, String>) -> String {
    hash(&serde_json::to_vec(obj).expect("string map"))
}

pub fn snapshot(c: &mut Client) -> Result<Catalog> {
    let mut objects = BTreeMap::new();
    c.batch_execute("SET search_path = pg_catalog, public")?;
    for row in c.query(include_str!("catalog.sql"), &[])? {
        let k: &str = row.try_get(0)?;
        let id: &str = row.try_get(1)?;
        let value: &str = row.try_get(2)?;
        let key = format!("{}.{}", k, hash(id.as_bytes()));
        ensure!(objects.insert(key, hash(value.as_bytes())).is_none() && objects.len() <= 4096);
    }
    Ok(Catalog {
        digest: fingerprint(&objects),
        objects,
    })
}

struct Explain(Value);
impl<'a> FromSql<'a> for Explain {
    fn accepts(t: &Type) -> bool {
        *t == Type::JSON
    }
    fn from_sql(
        _: &Type,
        bytes: &'a [u8],
    ) -> std::result::Result<Self, Box<dyn std::error::Error + Sync + Send>> {
        if bytes.len() > 1_048_576 {
            return Err("explain limit".into());
        }
        Ok(Self(serde_json::from_slice(bytes)?))
    }
}
fn label(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 48
        && s.bytes()
            .all(|c| c.is_ascii_alphabetic() || c == b' ' || c == b'-')
}
fn shape(root: &Value) -> Option<PlanShape> {
    fn walk(v: &Value, depth: u8, nodes: &mut Vec<Operator>) -> Option<()> {
        if nodes.len() >= 256 || depth > 32 {
            return None;
        }
        let kind = v["Node Type"].as_str()?;
        let join = v["Join Type"].as_str();
        if !label(kind) || join.is_some_and(|s| !label(s)) {
            return None;
        }
        let token = |key: &str| v[key].as_str().map(|s| hash(s.as_bytes()));
        nodes.push(Operator {
            depth,
            kind: kind.into(),
            parallel: v["Parallel Aware"].as_bool().unwrap_or(false),
            relation: token("Relation Name"),
            index: token("Index Name"),
            join: join.map(str::to_owned),
        });
        if let Some(list) = v.get("Plans") {
            for child in list.as_array()? {
                walk(child, depth + 1, nodes)?;
            }
        }
        Some(())
    }
    let mut nodes = vec![];
    walk(root, 0, &mut nodes)?;
    let cost = root["Total Cost"].as_f64()?;
    if !(0.0..1e15).contains(&cost) {
        return None;
    }
    Some(PlanShape {
        nodes,
        total_cost_milli: (cost * 1000.).round() as u64,
        rows: root["Plan Rows"].as_u64()?,
    })
}
pub fn explain(c: &mut Client, sql: &str) -> Option<PlanShape> {
    if !sql
        .split_whitespace()
        .next()?
        .eq_ignore_ascii_case("select")
    {
        return None;
    }
    let statement = format!("EXPLAIN (FORMAT JSON, COSTS TRUE) {sql}");
    let doc: Explain = c.query_one(&statement, &[&1i32]).ok()?.try_get(0).ok()?;
    shape(&doc.0[0]["Plan"])
}
pub fn rules(i: &Inputs, engine: &str) -> Vec<String> {
    let p = &i.plan;
    let ex = p
        .execution
        .clone()
        .unwrap_or_else(|| Execution::atomic(i.steps().len()));
    let lint = if pcp_spec::known_engine(engine, "2.4.0") {
        crate::lint::lint_steps
    } else {
        crate::lint::legacy_steps
    };
    lint(i.steps(), &ex, p.samples, p.policy.min_samples)
        .iter()
        .filter_map(|v| v["rule"].as_str().map(str::to_owned))
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect()
}
pub fn digest(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn valid_shape(plan: &PlanShape) -> bool {
    !plan.nodes.is_empty()
        && plan.nodes.len() <= 256
        && plan.nodes.iter().enumerate().all(|(i, n)| {
            (if i == 0 {
                n.depth == 0
            } else {
                n.depth > 0 && n.depth <= 32 && n.depth <= plan.nodes[i - 1].depth.saturating_add(1)
            }) && label(&n.kind)
                && n.join.as_deref().is_none_or(label)
                && n.relation.as_deref().is_none_or(digest)
                && n.index.as_deref().is_none_or(digest)
        })
}
pub fn validate(e: &Evidence) -> Result<()> {
    let Some(a) = &e.analysis else {
        ensure!(matches!(
            e.engine.as_str(),
            "0.0.1"
                | "0.1.0-m1"
                | "0.2.0-m2"
                | "0.2.1-m2"
                | "0.3.0-m3"
                | "0.4.0-m4"
                | "0.5.0-m5"
                | "0.6.0-m6"
                | "1.0.0"
                | "1.0.1"
                | "1.1.0"
        ));
        return Ok(());
    };
    ensure!(
        pcp_spec::known_engine(&e.engine, "1.2.0")
            && e.journal.is_some()
            && digest(&a.restored_schema_sha256)
            && a.expected_schema_sha256.as_deref().is_none_or(digest)
            && a.static_rules.windows(2).all(|w| w[0] < w[1])
            && a.static_rules.iter().all(|x| matches!(
                x.as_str(),
                "destructive_ddl"
                    | "exclusive_lock_ddl"
                    | "concurrent_in_transaction"
                    | "non_atomic_prefix"
                    | "insufficient_planned_samples"
            ))
    );
    if !a.profiles.is_empty() {
        let w = e.workload.as_ref().context("workload required")?;
        let width = a.profiles.len() / w.cases.len().max(1);
        ensure!(
            pcp_spec::known_engine(&e.engine, "1.3.0")
                && (1..=3).contains(&width)
                && a.profiles.len() == width * w.cases.len()
        );
        for (i, r) in a.profiles.iter().enumerate() {
            ensure!(r.slot == i % width && r.probe == w.cases[i / width].id);
            for p in [&r.before, &r.after].into_iter().flatten() {
                ensure!(
                    valid_shape(&p.shape)
                        && p.counters.len() == p.shape.nodes.len()
                        && p.counters[0].estimate == p.shape.rows
                        && p.counters[0].loops == 1
                );
            }
        }
    }
    for c in [&a.before, &a.after] {
        ensure!(c.objects.len() <= 4096 && c.digest == fingerprint(&c.objects));
        for (k, v) in &c.objects {
            let (kind, id) = k.split_once('.').context("catalog identity")?;
            ensure!(
                matches!(
                    kind,
                    "column" | "relation" | "constraint" | "index" | "trigger"
                ) && digest(id)
                    && digest(v)
            );
        }
    }
    if let Some(r) = &a.inverse {
        ensure!(
            e.migration_sqlstate.is_none()
                && (1..=16).contains(&r.steps)
                && digest(&r.schema_sha256)
                && r.assertions.len() == e.contracts.len()
                && r.sqlstate.as_deref().is_none_or(|s| s.len() == 5
                    && s.bytes()
                        .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit()))
        );
    }
    for p in [&a.plan_before, &a.plan_after]
        .into_iter()
        .flatten()
        .chain(a.inverse.iter().filter_map(|x| x.plan.as_ref()))
    {
        ensure!(valid_shape(p));
    }
    Ok(())
}
fn changes(a: &Analysis) -> Value {
    let mut delta = vec![];
    let before = &a.before.objects;
    let after = &a.after.objects;
    let keys: BTreeSet<_> = before.keys().chain(after.keys()).collect();
    for k in keys {
        let change = match (before.get(k), after.get(k)) {
            (None, Some(_)) => "added",
            (Some(_), None) => "removed",
            (Some(b), Some(c)) if b != c => "modified",
            _ => continue,
        };
        delta.push(json!({"object":k,"change":change}));
    }
    json!(delta)
}
fn lost_index(b: &PlanShape, p: &PlanShape) -> bool {
    b.nodes.iter().any(|n| {
        n.index.is_some()
            && n.relation.is_some()
            && p.nodes
                .iter()
                .any(|x| x.kind == "Seq Scan" && x.relation == n.relation)
    })
}
fn ratio(before: u64, after: u64) -> Option<u64> {
    if before == 0 {
        return None;
    }
    Some((u128::from(after) * 10000 / u128::from(before)).min(u128::from(u64::MAX)) as u64)
}
// Actual rows in EXPLAIN are per loop. Never add inclusive parent and child buffers.
fn measured(root: &Value) -> Option<MeasuredPlan> {
    let shape = shape(root)?;
    fn collect(node: &Value, out: &mut Vec<NodeCounters>) -> Option<()> {
        let actual = node["Actual Rows"].as_f64()?;
        if !(0.0..1e15).contains(&actual) {
            return None;
        }
        out.push(NodeCounters {
            estimate: node["Plan Rows"].as_u64()?,
            actual_milli: (actual * 1000.).round() as u64,
            loops: node["Actual Loops"].as_u64()?,
            shared_hits: node["Shared Hit Blocks"].as_u64()?,
            shared_reads: node["Shared Read Blocks"].as_u64()?,
            temp_written: node["Temp Written Blocks"].as_u64()?,
            workers: node
                .get("Workers Launched")
                .map_or(Some(0), Value::as_u64)?,
        });
        if let Some(children) = node.get("Plans") {
            for n in children.as_array()? {
                collect(n, out)?;
            }
        }
        Some(())
    }
    let mut counters = vec![];
    collect(root, &mut counters)?;
    if counters[0].loops != 1 {
        return None;
    }
    Some(MeasuredPlan { shape, counters })
}

pub fn measure(c: &mut Client, sql: &str, key: u32, timeout: u32) -> Option<MeasuredPlan> {
    let mut tx = c.build_transaction().read_only(true).start().ok()?;
    tx.batch_execute(&format!(
        "SET LOCAL statement_timeout = {}",
        timeout.clamp(10, 4000)
    ))
    .ok()?;
    let stmt = format!(
        "EXPLAIN (ANALYZE TRUE, BUFFERS TRUE, TIMING FALSE, SUMMARY FALSE, FORMAT JSON) {sql}"
    );
    let doc: Explain = tx
        .query_one(&stmt, &[&(key as i32)])
        .ok()?
        .try_get(0)
        .ok()?;
    tx.rollback().ok()?;
    measured(&doc.0[0]["Plan"])
}

fn qerror(c: &NodeCounters) -> Option<u64> {
    if c.loops == 0 {
        return None;
    }
    let a = c.estimate.saturating_mul(1000).max(1000);
    let b = c.actual_milli.max(1000);
    ratio(a.min(b), a.max(b))
}
fn summary(m: &MeasuredPlan) -> Value {
    let worst = m
        .counters
        .iter()
        .enumerate()
        .filter_map(|(i, c)| qerror(c).map(|q| (q, i)))
        .max();
    let shape = &m.shape;
    let root = &m.counters[0];
    json!({"shape":shape,"nodes":m.counters,"max_qerror_bps":worst.map(|x|x.0),"worst_node":worst.map(|x|x.1),
        "shared_blocks":root.shared_hits.saturating_add(root.shared_reads),"temp_written":root.temp_written,
        "sort_nodes":shape.nodes.iter().filter(|n|n.kind.ends_with("Sort")).count(),
        "joins":shape.nodes.iter().filter(|n|n.join.is_some()).map(|n|&n.kind).collect::<Vec<_>>()})
}
fn profile(r: &Profile) -> Value {
    let mut v = json!({"probe":r.probe,"slot":r.slot,"before":r.before.as_ref().map(summary),"after":r.after.as_ref().map(summary),"available":false});
    if let (Some(b), Some(a)) = (&r.before, &r.after) {
        v["available"] = json!(true);
        v["cost_ratio_bps"] = json!(ratio(b.shape.total_cost_milli, a.shape.total_cost_milli));
        v["shape_changed"] = json!(b.shape.nodes != a.shape.nodes);
        v["index_to_seq"] = json!(lost_index(&b.shape, &a.shape));
        v["join_changed"] = json!(v["before"]["joins"] != v["after"]["joins"]);
        v["new_temp_write"] =
            json!(b.counters[0].temp_written == 0 && a.counters[0].temp_written > 0);
        v["shared_block_ratio_bps"] = json!(ratio(
            v["before"]["shared_blocks"].as_u64().unwrap_or(0),
            v["after"]["shared_blocks"].as_u64().unwrap_or(0)
        ));
    }
    v
}
fn plans(a: &Analysis) -> Value {
    let mut result = json!({"before":a.plan_before,"after":a.plan_after,"available":false});
    if let (Some(b), Some(p)) = (&a.plan_before, &a.plan_after) {
        result["available"] = json!(true);
        result["shape_changed"] = json!(b.nodes != p.nodes);
        result["index_to_seq"] = json!(lost_index(b, p));
        result["cost_ratio_bps"] = json!(ratio(b.total_cost_milli, p.total_cost_milli));
    }
    result
}
pub fn project(e: &Evidence) -> Option<Value> {
    let a = e.analysis.as_ref()?;
    let j = e.journal.as_ref()?;
    let report = pcp_policy::evaluate(e, &e.policy);
    let plan = plans(a);
    let delta = changes(a);
    let mut factors = Vec::new();
    let mut points = 0u32;
    let mut add = |name: &str, n: u32| {
        points += n;
        factors.push(json!({"rule":name,"points":n}));
    };
    for rule in &a.static_rules {
        add(
            rule,
            match rule.as_str() {
                "destructive_ddl" => 35,
                "non_atomic_prefix" => 20,
                "exclusive_lock_ddl" => 10,
                "concurrent_in_transaction" => 30,
                _ => 10,
            },
        );
    }
    if !delta.as_array()?.is_empty() {
        add("schema_change", 5)
    }
    if delta.as_array()?.iter().any(|d| d["change"] == "removed") {
        add("object_removed", 15)
    }
    if plan["available"] != true {
        add("plan_unknown", 15)
    }
    if plan["index_to_seq"] == true {
        add("index_to_seq", 30)
    }
    if plan["cost_ratio_bps"].as_u64().is_some_and(|n| n >= 20000) {
        add("estimated_cost_doubled", 15)
    }
    if j.outcome() == "partial" {
        add("partial_commit", 40)
    }
    if e.migration_sqlstate.is_some() {
        add("migration_failure", 35)
    }
    if e.migration_sqlstate.is_none() && a.inverse.is_none() {
        add("inverse_untested", 10)
    }
    if report.checks.iter().any(|c| {
        matches!(
            c.rule.as_str(),
            "inverse" | "expected_schema" | "restore_schema"
        ) && c.status != Status::Pass
    }) {
        add("recovery_or_schema_mismatch", 50)
    }
    if report.verdict == Status::Fail {
        add("policy_failure", 30)
    }
    if report.verdict == Status::Inconclusive {
        add("insufficient_evidence", 25)
    }
    let score = points.min(100);
    let band = match score {
        0..=19 => "low",
        20..=49 => "moderate",
        50..=74 => "high",
        _ => "critical",
    };
    let mut rollback = json!({"state":"not_tested","forward_outcome":j.outcome(),"committed":j.committed(),
        "fresh_restore_schema_match":a.before.digest==a.restored_schema_sha256});
    if let Some(r) = &a.inverse {
        let status = pcp_policy::inverse_status(a, r);
        rollback["state"] = json!(match status {
            Status::Pass => "verified",
            Status::Fail => "failed",
            Status::Inconclusive => "inconclusive",
        });
        rollback["sqlstate"] = json!(r.sqlstate);
        rollback["schema_match"] = json!(r.schema_sha256 == a.before.digest);
        rollback["protected_rows"] = json!(pcp_policy::compare(r.protected_rows.as_ref()));
        rollback["assertions"] = json!(r.assertions);
        rollback["plan_restored"] = json!(
            a.plan_before
                .as_ref()
                .zip(r.plan.as_ref())
                .map(|(b, p)| b.nodes == p.nodes)
        );
    } else if let Some(r) = &j.recheck {
        let rows = pcp_policy::compare(r.protected_rows.as_ref());
        let clean = rows == Status::Pass
            && r.assertions.iter().all(|x| *x == Some(true))
            && a.before.digest == a.after.digest;
        rollback["state"] = json!(if j.committed() > 0 {
            "partial_commit"
        } else if clean && j.outcome() == "rolled_back" {
            "transaction_restored"
        } else {
            "recovery_required"
        });
        rollback["protected_rows"] = json!(rows);
        rollback["schema_match"] = json!(a.before.digest == a.after.digest);
    }
    let mut output = json!({"schema":"pgchangeproof.analysis/1","risk":{"model":"review/1","score":score,"band":band,"factors":factors},
        "plan":plan,"drift":{"before":a.before.digest,"after":a.after.digest,"changes":delta,
        "expected_match":a.expected_schema_sha256.as_ref().map(|h|*h==a.after.digest)},"rollback":rollback});
    if !a.profiles.is_empty() {
        output["profiles"] = Value::Array(a.profiles.iter().map(profile).collect());
    }
    Some(output)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn plan_keeps_topology_and_discards_literals() {
        let plan=shape(&json!({"Node Type":"Nested Loop","Total Cost":12.5,"Plan Rows":1,"Join Type":"Inner",
            "Plans":[{"Node Type":"Index Scan","Index Name":"private_index","Filter":"private_literal",
                      "Relation Name":"private_table"},{"Node Type":"Seq Scan","Relation Name":"another"}]})).unwrap();
        assert_eq!(plan.total_cost_milli, 12500);
        assert_eq!(plan.nodes[1].depth, 1);
        assert!(valid_shape(&plan));
        assert!(!serde_json::to_string(&plan).unwrap().contains("private_"));
    }
    #[test]
    fn zero_and_large_costs() {
        assert_eq!(ratio(0, 12), None);
        assert_eq!(ratio(u64::MAX, u64::MAX), Some(10000));
        assert_eq!(ratio(100, 200), Some(20000));
    }
    #[test]
    fn index_loss_requires_same_relation() {
        let doc = |node: &str, rel: &str| {
            shape(&json!({"Node Type":node,"Relation Name":rel,"Index Name":"idx","Total Cost":2,"Plan Rows":10})).unwrap()
        };
        let baseline = doc("Index Scan", "ledger");
        assert!(!lost_index(&baseline, &doc("Seq Scan", "other")));
        assert!(lost_index(&baseline, &doc("Seq Scan", "ledger")));
    }
    #[test]
    fn catalog_digest_distinguishes_definition_changes() {
        let mut data = BTreeMap::new();
        data.insert("column".to_owned(), "original".to_owned());
        let initial = fingerprint(&data);
        data.insert("column".to_owned(), "updated".to_owned());
        assert_ne!(initial, fingerprint(&data));
    }
    #[test]
    fn invalid_or_overdeep_shapes_are_unavailable() {
        assert!(shape(&json!({"Node Type":"Result","Plan Rows":1})).is_none());
        let mut plan = json!({"Node Type":"Result"});
        for _ in 0..34 {
            plan = json!({"Node Type":"Result","Plans":[plan],"Total Cost":1,"Plan Rows":1});
        }
        assert!(shape(&plan).is_none());
    }
}

#[cfg(test)]
mod profile_tests {
    use super::*;
    #[test]
    fn per_loop_estimation_and_redaction() {
        let mut root = json!({"Node Type":"Nested Loop","Total Cost":2.4,"Plan Rows":2,"Actual Rows":8,
            "Actual Loops":1,"Shared Hit Blocks":12,"Shared Read Blocks":3,"Temp Written Blocks":0,
            "Filter":"discard_this","Plans":[{"Node Type":"Index Scan","Plan Rows":5,"Actual Rows":0.5,
            "Actual Loops":8,"Shared Hit Blocks":11,"Shared Read Blocks":0,"Temp Written Blocks":0}]});
        let s = summary(&measured(&root).unwrap());
        assert_eq!(s["max_qerror_bps"], 50000);
        assert_eq!(s["shared_blocks"], 15);
        assert_eq!(s["worst_node"], 1);
        assert!(!s.to_string().contains("discard_this"));
        root["Plans"][0]["Actual Loops"] = json!(0);
        assert_eq!(summary(&measured(&root).unwrap())["max_qerror_bps"], 40000);
        root["Plans"][0]["Actual Rows"] = Value::Null;
        assert!(measured(&root).is_none());
    }
}
