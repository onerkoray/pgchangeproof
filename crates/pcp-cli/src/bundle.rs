use crate::hash;
use anyhow::{Result, ensure};
use pcp_evidence::Snapshot;
use pcp_spec::*;
use serde::{Deserialize, Serialize};
use std::{collections::BTreeMap, path::Path};
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema: String,
    files: BTreeMap<String, String>,
}
fn summary(r: &Report, e: &Evidence) -> String {
    let mut out = format!(
        "# PostgreSQL change report\n\n**{:?}** · PostgreSQL {} · trueup {} · migration {} µs\n\n| Check | Result | Observation |\n|---|---|---|\n",
        r.verdict, e.postgres, e.trueup, e.migration_us
    );
    if let Some(rt) = &e.runtime {
        out.push_str(&format!("| Docker limits | Verified | {} mCPU, {} MiB RAM, {} processes, {} MiB tmpfs |\n| Runtime | Verified | Network {}, read-only root {}, cleanup confirmed {} |\n",rt.cpu_millis,rt.memory_mib,rt.pids,rt.tmp_mib,rt.network,rt.read_only,rt.cleanup_confirmed));
    }
    for f in &r.checks {
        out += &format!("| {} | {:?} | {} |\n", f.rule, f.status, f.detail)
    }
    out += &format!(
        "\nRequired post p95 ≤ {} µs with at least {} successes. Reader wait ≤ {} ms.\n\n",
        r.policy.max_post_p95_us, r.policy.min_samples, r.policy.max_wait_ms
    );
    if let Some(j) = &e.journal {
        out += &format!(
            "\n## Migration · {}\n\n| Step | Mode | State | Time (µs) |\n|---|---|---|---:|\n",
            j.outcome()
        );
        for (s, m) in j.steps.iter().zip(&j.execution.modes) {
            out += &format!(
                "| {} | {:?} | {:?} | {} |\n",
                s.ordinal,
                m,
                s.state,
                s.elapsed_us
                    .map(|v| v.to_string())
                    .unwrap_or_else(|| "—".into())
            );
        }
        if let Some(f) = &j.failure {
            out += &format!(
                "\n{:?} error at step {} · SQLSTATE {}. {} step(s) committed.\n",
                f.phase,
                f.at,
                f.sqlstate,
                j.committed()
            );
        }
        if let Some(r) = &j.recheck {
            out += "\n### Candidate after failure · independent connection\n\n";
            for (c, v) in e.contracts.iter().zip(&r.assertions) {
                out += &format!(
                    "- {} · {}\n",
                    c.id,
                    v.map(|v| v.to_string()).unwrap_or_else(|| "unknown".into())
                );
            }
            out += &format!(
                "- Protected rows compared with baseline · {:?}\n",
                pcp_policy::compare(r.protected_rows.as_ref())
            );
        }
        out += "\n";
    }
    if pcp_spec::known_engine(&e.engine, "0.3.0-m3") {
        if let Some(load) = &e.workload {
            out += &format!(
                "\n{} readers, {} probes, {} ms target lock sampling interval. Measurement gaps can hide short waits.\n",
                load.clients,
                load.cases.len(),
                load.poll_ms
            );
        }
        if let Some(a) = crate::analysis::project(e) {
            out += &format!(
                "\n## Migration analysis\n\nRisk {} / 100 · {} catalog changes · rollback {}\n",
                a["risk"]["score"],
                a["drift"]["changes"].as_array().map_or(0, Vec::len),
                a["rollback"]["state"].as_str().unwrap_or("unknown")
            );
        }
        out += "\nOnly declared probes, contracts and the protected table are covered. Fixture restoration does not test inverse migration.\n";
        return out;
    }
    out += "Only the selected table, SQL assertions and one synthetic reader are covered. Short waits may be missed. The fresh restore checks the fixture. Production rollback and production latency remain untested.\n";
    out
}
fn contents(e: &Evidence, r: &Report) -> Result<[(&'static str, Vec<u8>); 3]> {
    Ok([
        ("observations.json", serde_json::to_vec_pretty(e)?),
        ("report.json", serde_json::to_vec_pretty(r)?),
        ("summary.md", summary(r, e).into_bytes()),
    ])
}
pub fn save(path: &Path, e: &Evidence, r: &Report) -> Result<String> {
    let parts = contents(e, r)?;
    let files = parts
        .iter()
        .map(|(name, b)| (name.to_string(), hash(b)))
        .collect();
    let raw = serde_json::to_vec_pretty(&Manifest {
        schema: "pgchangeproof.manifest/0".into(),
        files,
    })?;
    let pin = hash(&raw);
    let [(_, obs), (_, report), (_, md)] = parts;
    let snapshot = Snapshot([raw, obs, report, md]);
    validate(&snapshot, Some(&pin))?;
    crate::check_cancel()?;
    snapshot.write_directory(path)?;
    Ok(pin)
}
pub fn load(root: &Path, pin: Option<&str>) -> Result<Evidence> {
    validate(&Snapshot::open(root)?, pin)
}
pub fn load_with_digests(root: &Path, pin: Option<&str>) -> Result<(Evidence, String, String)> {
    let snapshot = Snapshot::open(root)?;
    let e = validate(&snapshot, pin)?;
    let manifest_sha256 = hash(&snapshot.0[0]);
    let archive_sha256 = hash(&snapshot.encode()?);
    Ok((e, manifest_sha256, archive_sha256))
}
pub fn validate(snapshot: &Snapshot, pin: Option<&str>) -> Result<Evidence> {
    let raw = snapshot.0[0].as_slice();
    ensure!(pin.is_none_or(|x| x == hash(raw)));
    let m: Manifest = serde_json::from_slice(raw)?;
    ensure!(
        m.schema == "pgchangeproof.manifest/0"
            && m.files.len() == 3
            && serde_json::to_vec_pretty(&m)? == raw
    );
    let b = snapshot.0[1].as_slice();
    let e: Evidence = serde_json::from_slice(b)?;
    crate::analysis::validate(&e)?;
    ensure!(
        (match (e.schema.as_str(), &e.journal) {
            (FORMAT, None) => matches!(e.engine.as_str(), "0.1.0-m1" | "0.0.1"),
            (CURRENT | ADVANCED, Some(j)) =>
                j.valid(e.migration_sqlstate.as_deref(), e.contracts.len()),
            _ => false,
        }) && e.check_workload()
            && e.policy.valid()
            && (100..=10000).contains(&e.samples)
            && e.contracts
                .iter()
                .all(|c| crate::experiment::valid_id(&c.id))
    );
    let hex = |s: &str, n: usize| {
        s.len() == n
            && s.bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    };
    let mut ids = std::collections::HashSet::new();
    ensure!(
        hex(&e.input_sha256, 64)
            && hex(&e.dump_sha256, 64)
            && (1..=32).contains(&e.contracts.len())
            && e.contracts.iter().all(|c| ids.insert(&c.id))
            && e.trueup == "0.8.2"
            && (e.postgres.starts_with("16.")
                || e.postgres.starts_with("17.")
                || e.postgres.starts_with("18."))
            && e.postgres.len() <= 32
            && e.postgres.bytes().all(|b| b.is_ascii_digit() || b == b'.')
            && e.migration_sqlstate.as_ref().is_none_or(|v| v.len() == 5
                && v.bytes()
                    .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit()))
            && e.locks.blocked_polls <= e.locks.polls
    );
    if let Some(rt) = &e.runtime {
        ensure!(hex(&rt.run_id, 32));
        crate::docker::Limits {
            pg: e.postgres[..2].parse()?,
            image: rt.image_id.clone(),
            cpu_millis: rt.cpu_millis,
            memory_mib: rt.memory_mib,
            pids: rt.pids,
            tmp_mib: rt.tmp_mib,
            deadline_s: rt.deadline_s,
        }
        .validate()?;
        ensure!(
            rt.cleanup_confirmed
                && rt.read_only
                && rt.network == "none"
                && rt.cgroup_memory == u64::from(rt.memory_mib) * 1048576
                && rt.cgroup_pids == rt.pids
                && rt.cgroup_cpu == format!("{} 100000", u64::from(rt.cpu_millis) * 100)
        );
    }
    let r = pcp_policy::evaluate(&e, &e.policy);
    for ((name, bytes), actual) in contents(&e, &r)?.into_iter().zip(&snapshot.0[1..]) {
        ensure!(m.files.get(name) == Some(&hash(&bytes)) && *actual == bytes)
    }
    Ok(e)
}

/// Validate the expected input independently of bundle self-consistency.
pub fn bind(
    input: &crate::experiment::Inputs,
    e: &Evidence,
    pg: u16,
    require_docker: bool,
) -> Result<()> {
    let p = &input.plan;
    if let Some(a) = &e.analysis {
        ensure!(
            a.static_rules == crate::analysis::rules(input, &e.engine)
                && a.expected_schema_sha256 == p.expected_schema_sha256
                && a.inverse.as_ref().map(|r| r.steps)
                    == p.rollback
                        .as_ref()
                        .filter(|_| e.migration_sqlstate.is_none())
                        .map(Vec::len)
        );
    } else {
        ensure!(p.rollback.is_none() && p.expected_schema_sha256.is_none());
    }
    ensure!(
        e.input_sha256 == input.digest
            && e.postgres.starts_with(&format!("{pg}."))
            && e.samples == p.samples
            && e.trueup == "0.8.2"
            && (!require_docker || e.runtime.is_some())
            && serde_json::to_vec(&p.policy)? == serde_json::to_vec(&e.policy)?
            && p.contracts
                .iter()
                .map(|c| &c.id)
                .eq(e.contracts.iter().map(|c| &c.id))
    );
    let j = e
        .journal
        .as_ref()
        .ok_or_else(|| anyhow::anyhow!("missing journal"))?;
    ensure!(
        j.execution
            == p.execution
                .clone()
                .unwrap_or_else(|| Execution::atomic(p.migration.len()))
    );
    ensure!(
        e.analysis.as_ref().map_or(0, |a| a.profiles.len())
            == p.workload
                .as_ref()
                .map_or(0, |w| (1 + w.extra.len()) * w.profile_keys.len())
    );
    match (&p.workload, &e.workload) {
        (None, None) => (),
        (Some(w), Some(l)) => {
            ensure!(
                w.clients == l.clients
                    && w.seed == l.seed
                    && w.poll_ms == l.poll_ms
                    && l.cases
                        .iter()
                        .skip(1)
                        .map(|c| &c.id)
                        .eq(w.extra.iter().map(|q| &q.id))
            );
            for case in &l.cases {
                for phase in [&case.baseline, &case.post] {
                    for (id, count) in phase.attempts.iter().enumerate() {
                        let max = (p.samples + w.clients - 1 - id as u32) / w.clients;
                        ensure!(*count <= max);
                    }
                }
            }
        }
        _ => anyhow::bail!("profile mismatch"),
    }
    Ok(())
}
