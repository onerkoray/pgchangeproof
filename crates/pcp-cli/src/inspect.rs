//! Read-only sanitized evidence inspection for dashboards, audits, and offline tooling.
//! Never emits raw SQL, connection strings, or fixture rows.
use crate::{bundle, experiment};
use anyhow::{Result, ensure};
use pcp_spec::{Evidence, Policy, Report};
use serde_json::{Value, json};
use std::path::PathBuf;

#[derive(clap::Args)]
pub struct InspectArgs {
    /// Path to a portable .pcpe archive or an unpacked evidence directory.
    #[arg(long)]
    bundle: PathBuf,
    /// Optional expected SHA-256 hex digest of manifest.json.
    #[arg(long)]
    sha256: Option<String>,
    /// Optional Ed25519 signature envelope to verify producer identity.
    #[arg(long, requires = "pubkey")]
    sig: Option<PathBuf>,
    /// Trusted Ed25519 public key JSON.
    #[arg(long, requires = "sig")]
    pubkey: Option<PathBuf>,
    /// Optional override policy JSON to simulate against the same measurements.
    #[arg(long)]
    policy: Option<PathBuf>,
}

fn project_metrics(e: &Evidence) -> Value {
    let journal_summary = e.journal.as_ref().map(|j| {
        json!({
            "steps_total": j.steps.len(),
            "committed": j.committed(),
            "outcome": j.outcome(),
            "sqlstate": e.migration_sqlstate,
            "failure_step": j.failure.as_ref().map(|f| f.at),
            "failure_phase": j.failure.as_ref().map(|f| format!("{:?}", f.phase).to_lowercase()),
        })
    });
    let contracts_passed = e.contracts.iter().filter(|c| c.after == Some(true)).count();
    json!({
        "baseline_p95_us": pcp_policy::p95(&e.baseline, 1),
        "during_p95_us": pcp_policy::p95(&e.during, 1),
        "post_p95_us": pcp_policy::p95(&e.post, 1),
        "window_counts": {
            "baseline": e.baseline.us.len(),
            "during": e.during.us.len(),
            "post": e.post.us.len(),
            "baseline_errors": e.baseline.errors,
            "during_errors": e.during.errors,
            "post_errors": e.post.errors,
        },
        "locks": {
            "polls": e.locks.polls,
            "blocked_polls": e.locks.blocked_polls,
            "max_wait_us": e.locks.max_wait_us,
            "max_gap_us": e.locks.max_gap_us,
            "unknown": e.locks.unknown,
        },
        "journal_summary": journal_summary,
        "protected_rows_changed": e.delta.as_ref().map(|d| d.changed),
        "contracts_total": e.contracts.len(),
        "contracts_passed": contracts_passed,
    })
}

fn build_output(
    e: &Evidence,
    manifest_pinned: bool,
    manifest_sha256: &str,
    archive_sha256: &str,
    signer_key_id: Option<&str>,
    original_report: &Report,
    reviewed_report: Option<&Report>,
) -> Value {
    json!({
        "schema": "pgchangeproof.inspect/1",
        "integrity": "valid",
        "manifest_pinned": manifest_pinned,
        "manifest_sha256": manifest_sha256,
        "archive_sha256": archive_sha256,
        "signature_verified": signer_key_id.is_some(),
        "signer_key_id": signer_key_id,
        "engine": e.engine,
        "schema_version": e.schema,
        "postgres": e.postgres,
        "docker": e.runtime.is_some(),
        "runtime": e.runtime,
        "samples": e.samples,
        "migration_us": e.migration_us,
        "migration_sqlstate": e.migration_sqlstate,
        "policy": e.policy,
        "recorded_verdict": original_report.verdict,
        "reviewed_verdict": reviewed_report.map(|r| r.verdict),
        "metrics": project_metrics(e),
        "analysis": crate::analysis::project(e),
        "checks": original_report.checks,
        "reviewed_checks": reviewed_report.map(|r| &r.checks),
    })
}

pub fn run(args: InspectArgs, code: &mut u8) -> Result<u8> {
    let override_policy = match &args.policy {
        Some(path) => {
            *code = 2;
            let raw = experiment::read(path, 16384)?;
            let p: Policy = serde_json::from_slice(&raw)?;
            ensure!(p.valid(), "invalid policy");
            Some(p)
        }
        None => None,
    };

    *code = 3;
    let (e, manifest_sha256, archive_sha256) =
        bundle::load_with_digests(&args.bundle, args.sha256.as_deref())?;

    if let Some(p) = &override_policy {
        *code = 2;
        ensure!(
            p.max_regression_bps.is_some() == e.workload.is_some(),
            "policy profile mismatch"
        );
        *code = 3;
    }

    let mut signer_key_id: Option<String> = None;
    if let (Some(sig_path), Some(pub_path)) = (&args.sig, &args.pubkey) {
        let store = pcp_sign::load_trust_store(pub_path)?;
        let env = pcp_sign::load_signature(sig_path)?;
        let pub_meta = store.verify_evidence(&env, &manifest_sha256, &archive_sha256)?;
        signer_key_id = Some(pub_meta.key_id.clone());
    }

    let original_report = pcp_policy::evaluate(&e, &e.policy);
    let reviewed_report = override_policy
        .as_ref()
        .map(|p| pcp_policy::evaluate(&e, p));
    let out = build_output(
        &e,
        args.sha256.is_some(),
        &manifest_sha256,
        &archive_sha256,
        signer_key_id.as_deref(),
        &original_report,
        reviewed_report.as_ref(),
    );
    println!("{out}");
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use pcp_spec::{Check, Diff, Locks, Status, Window};

    #[test]
    fn projects_latency_and_verdict_without_raw_windows() {
        let e = Evidence {
            analysis: None,
            runtime: None,
            schema: pcp_spec::FORMAT.into(),
            engine: env!("CARGO_PKG_VERSION").into(),
            postgres: "17.12".into(),
            trueup: "0.8.2".into(),
            input_sha256: "0".repeat(64),
            dump_sha256: "1".repeat(64),
            policy: Policy {
                max_wait_ms: 100,
                max_post_p95_us: 10_000,
                min_samples: 100,
                max_regression_bps: None,
            },
            samples: 100,
            migration_sqlstate: None,
            migration_us: 4200,
            journal: None,
            workload: None,
            contracts: vec![Check {
                id: "c1".into(),
                before: Some(true),
                after: Some(true),
                restored: Some(true),
            }],
            baseline: Window {
                us: (1..=100).map(|v| v * 10).collect(),
                errors: 0,
                truncated: false,
            },
            during: Window {
                us: vec![500, 600],
                errors: 0,
                truncated: false,
            },
            post: Window {
                us: (1..=100).map(|v| v * 20).collect(),
                errors: 0,
                truncated: false,
            },
            locks: Locks {
                polls: 10,
                max_gap_us: 1000,
                max_wait_us: 500,
                blocked_polls: 0,
                unknown: false,
            },
            delta: Some(Diff {
                compared: true,
                same_columns: true,
                changed: 0,
                missing: 0,
                added: 0,
                source_rows: 10,
                target_rows: 10,
            }),
            restoration: Diff {
                compared: true,
                same_columns: true,
                changed: 0,
                missing: 0,
                added: 0,
                source_rows: 10,
                target_rows: 10,
            },
        };
        let strict = Policy {
            max_wait_ms: 100,
            max_post_p95_us: 1000,
            min_samples: 100,
            max_regression_bps: None,
        };
        let orig = pcp_policy::evaluate(&e, &e.policy);
        let rev = pcp_policy::evaluate(&e, &strict);
        let out = build_output(
            &e,
            true,
            &"a".repeat(64),
            &"b".repeat(64),
            Some("5954792f0c356104"),
            &orig,
            Some(&rev),
        );
        assert_eq!(out["schema"], "pgchangeproof.inspect/1");
        assert_eq!(out["recorded_verdict"], json!(Status::Pass));
        assert_eq!(out["reviewed_verdict"], json!(Status::Fail));
        assert_eq!(out["metrics"]["baseline_p95_us"], 950);
        assert_eq!(out["metrics"]["post_p95_us"], 1900);
        assert_eq!(out["metrics"]["contracts_passed"], 1);
        assert_eq!(out["signature_verified"], true);
        assert!(out["metrics"].get("us").is_none());
    }
}
