//! Multi-major admission. Original and independently supplied policies both have veto power.
//! Optional Ed25519 verification binds all submitted evidence archives to a trusted producer key.
use crate::{bundle, experiment, hash};
use anyhow::{Context, Result, ensure};
use pcp_spec::{Policy, Status};
use serde_json::json;
use std::path::PathBuf;

#[derive(clap::Args)]
pub struct Args {
    #[arg(long)]
    plan: PathBuf,
    /// Additional policy checked against the same measurements.
    #[arg(long)]
    policy: PathBuf,
    #[arg(long)]
    pg16: PathBuf,
    #[arg(long)]
    pin16: String,
    #[arg(long)]
    pg17: PathBuf,
    #[arg(long)]
    pin17: String,
    /// Include PostgreSQL 18. Signed runs must supply a third signature.
    #[arg(long, requires = "pin18")]
    pg18: Option<PathBuf>,
    #[arg(long, requires = "pg18")]
    pin18: Option<String>,
    #[arg(long, requires_all = ["pg18", "pubkey"])]
    sig18: Option<PathBuf>,
    /// Fail closed when the third receipt is missing.
    #[arg(long, requires = "pg18")]
    require_pg18: bool,
    /// Accept only the verifier's own engine version, including patch version.
    #[arg(long)]
    require_current_engine: bool,
    /// Require one active signing identity across every supplied major.
    #[arg(long, requires = "pubkey")]
    require_single_signer: bool,
    /// Block if any recorded review score exceeds the threshold. Requires plan evidence.
    #[arg(long, value_parser = clap::value_parser!(u8).range(0..=100))]
    max_risk: Option<u8>,
    /// Require complete measured profiles and cap each estimated cost ratio (10000 = unchanged).
    #[arg(long)]
    max_profile_cost_bps: Option<u32>,
    /// Block when scoped catalog digests disagree between PostgreSQL versions.
    #[arg(long)]
    require_schema_match: bool,
    /// Require a successful explicit inverse rehearsal on every version.
    #[arg(long)]
    require_rollback: bool,
    /// Optional trusted Ed25519 public key JSON to verify producer signatures.
    #[arg(long, requires_all = ["sig16", "sig17"])]
    pubkey: Option<PathBuf>,
    /// Ed25519 signature envelope for the PostgreSQL 16 bundle.
    #[arg(long, requires = "pubkey")]
    sig16: Option<PathBuf>,
    /// Ed25519 signature envelope for the PostgreSQL 17 bundle.
    #[arg(long, requires = "pubkey")]
    sig17: Option<PathBuf>,
    /// Accept native receipts only for lab diagnostics. Never authorizes a merge.
    #[arg(long)]
    native_lab: bool,
}

fn combine(a: Status, b: Status) -> Status {
    use Status::*;
    match (a, b) {
        (Fail, _) | (_, Fail) => Fail,
        (Inconclusive, _) | (_, Inconclusive) => Inconclusive,
        _ => Pass,
    }
}

pub fn run(args: Args, code: &mut u8) -> Result<u8> {
    let inputs = experiment::Inputs::load(&args.plan)?;
    let raw = experiment::read(&args.policy, 16384)?;
    let policy: Policy = serde_json::from_slice(&raw)?;
    ensure!(
        policy.valid() && policy.max_regression_bps.is_some() == inputs.plan.workload.is_some()
    );
    *code = 3;
    let verifier = match &args.pubkey {
        Some(path) => Some(pcp_sign::load_trust_store(path)?),
        None => None,
    };
    let mut rows = Vec::new();
    let mut result = Status::Pass;
    let mut pair_engine: Option<String> = None;
    let mut first_signer_id: Option<String> = None;
    let mut sources = vec![
        (16, args.pg16, args.pin16, args.sig16),
        (17, args.pg17, args.pin17, args.sig17),
    ];
    if let (Some(path), Some(pin)) = (args.pg18, args.pin18) {
        sources.push((18, path, pin, args.sig18));
    }
    for (pg, path, pin, sig_path) in sources {
        let (e, manifest_sha256, archive_sha256) = bundle::load_with_digests(&path, Some(&pin))?;
        bundle::bind(&inputs, &e, pg, !args.native_lab)?;
        ensure!(
            e.runtime.is_none() == args.native_lab && pcp_spec::known_engine(&e.engine, "0.4.0-m4")
        );
        if args.require_current_engine {
            ensure!(
                e.engine == env!("CARGO_PKG_VERSION"),
                "unexpected engine version"
            );
        }
        match &pair_engine {
            None => pair_engine = Some(e.engine.clone()),
            Some(prev) => ensure!(prev == &e.engine, "engine version mismatch"),
        }
        let mut sig_verified = false;
        let mut signer_key_id: Option<String> = None;
        if let Some(store) = &verifier {
            let sp = sig_path.as_deref().context("missing signature path")?;
            let env = pcp_sign::load_signature(sp)?;
            let pub_meta = store.verify_evidence(&env, &manifest_sha256, &archive_sha256)?;
            if args.require_single_signer {
                ensure!(
                    first_signer_id
                        .as_ref()
                        .is_none_or(|id| id == &pub_meta.key_id),
                    "expected one signer"
                );
            }
            sig_verified = true;
            if first_signer_id.is_none() {
                first_signer_id = Some(pub_meta.key_id.clone());
            }
            signer_key_id = Some(pub_meta.key_id.clone());
        }
        let original = pcp_policy::evaluate(&e, &e.policy);
        let reviewed = pcp_policy::evaluate(&e, &policy);
        let detail = crate::analysis::project(&e);
        let mut decision = combine(original.verdict, reviewed.verdict);
        let mut analysis_findings = Vec::new();
        let mut enforce = |rule: &str, status: Status| {
            if status != Status::Pass {
                analysis_findings.push(rule.to_owned());
                decision = combine(decision, status);
            }
        };
        if let Some(limit) = args.max_risk {
            let risk = detail.as_ref().and_then(|d| d["risk"]["score"].as_u64());
            enforce(
                "max_risk",
                match risk {
                    Some(n) if n > u64::from(limit) => Status::Fail,
                    Some(_)
                        if detail
                            .as_ref()
                            .is_some_and(|d| d["plan"]["available"] == true) =>
                    {
                        Status::Pass
                    }
                    _ => Status::Inconclusive,
                },
            );
        }
        if let Some(limit) = args.max_profile_cost_bps {
            let mut outcome = Status::Inconclusive;
            if let Some(rows) = detail
                .as_ref()
                .and_then(|d| d["profiles"].as_array())
                .filter(|a| !a.is_empty())
            {
                outcome = rows.iter().fold(Status::Pass, |state, r| {
                    combine(
                        state,
                        match r["cost_ratio_bps"].as_u64() {
                            Some(n) if n > u64::from(limit) => Status::Fail,
                            Some(_) => Status::Pass,
                            None => Status::Inconclusive,
                        },
                    )
                });
            }
            enforce("max_profile_cost_bps", outcome);
        }
        if args.require_rollback {
            enforce(
                "require_rollback",
                match detail
                    .as_ref()
                    .and_then(|d| d["rollback"]["state"].as_str())
                {
                    Some("verified") => Status::Pass,
                    Some("failed" | "partial_commit" | "recovery_required") => Status::Fail,
                    _ => Status::Inconclusive,
                },
            );
        }
        result = combine(result, decision);
        let flags = |r: &pcp_spec::Report| {
            r.checks
                .iter()
                .filter(|c| c.status != Status::Pass)
                .map(|c| c.rule.clone())
                .collect::<Vec<_>>()
        };
        rows.push(json!({
            "analysis":detail,
            "analysis_findings":analysis_findings,
            "postgres": e.postgres,
            "engine": e.engine,
            "manifest_sha256": pin,
            "archive_sha256": archive_sha256,
            "signature_verified": sig_verified,
            "signer_key_id": signer_key_id,
            "original": original.verdict,
            "reviewed": reviewed.verdict,
            "effective": decision,
            "original_findings": flags(&original),
            "reviewed_findings": flags(&reviewed)
        }));
    }
    let all_present = rows.iter().all(|r| !r["analysis"].is_null());
    let same = |field: &str| {
        all_present
            && rows
                .iter()
                .all(|r| r["analysis"]["drift"][field] == rows[0]["analysis"]["drift"][field])
    };
    let catalog_equal = all_present.then(|| same("before") && same("after"));
    let comparable = all_present
        && rows
            .iter()
            .all(|r| r["analysis"]["plan"]["available"] == true);
    let equal_plans = |field: &str| {
        comparable.then(|| {
            rows.iter().all(|r| {
                r["analysis"]["plan"][field]["nodes"] == rows[0]["analysis"]["plan"][field]["nodes"]
            })
        })
    };
    if args.require_schema_match {
        result = combine(
            result,
            match catalog_equal {
                Some(true) => Status::Pass,
                Some(false) => Status::Fail,
                None => Status::Inconclusive,
            },
        );
    }
    let allow = result == Status::Pass && !args.native_lab;
    let signer_key_id =
        first_signer_id.filter(|id| rows.iter().all(|r| r["signer_key_id"] == id.as_str()));
    println!(
        "{}",
        json!({
            "schema": "pgchangeproof.gate/1",
            "allow": allow,
            "verdict": result,
            "runtime": if args.native_lab { "native" } else { "docker" },
            "input_sha256": inputs.digest,
            "policy_sha256": hash(&raw),
            "signatures_verified": verifier.is_some(),
            "signer_key_id": signer_key_id,
            "comparison":{"catalog_equal":catalog_equal,"baseline_shapes_equal":equal_plans("before"),"candidate_shapes_equal":equal_plans("after"),
              "max_risk":args.max_risk,"require_rollback":args.require_rollback,"require_schema_match":args.require_schema_match},
            "versions": rows
        })
    );
    Ok(if !allow && result == Status::Pass {
        3
    } else {
        result.exit()
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn every_nonpass_has_veto_power() {
        use Status::*;
        for a in [Pass, Inconclusive, Fail] {
            for b in [Pass, Inconclusive, Fail] {
                assert_eq!(combine(a, b) == Pass, a == Pass && b == Pass);
                assert_eq!(combine(a, b) == Fail, a == Fail || b == Fail);
                assert_eq!(combine(a, b), combine(b, a));
            }
        }
    }
}
