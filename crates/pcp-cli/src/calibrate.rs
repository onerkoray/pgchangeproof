//! Compare independent paired runs without pooling samples across probes or versions.
use crate::{bundle, experiment};
use anyhow::{Context, Result, ensure};
use pcp_spec::{Status, Window};
use serde_json::json;
use std::{
    collections::{BTreeMap, BTreeSet},
    path::PathBuf,
};

#[derive(clap::Args)]
pub struct Args {
    #[arg(long)]
    plan: PathBuf,
    #[arg(long,value_parser=clap::value_parser!(u16).range(16..=18))]
    pg: u16,
    #[arg(long)]
    pubkey: PathBuf,
    /// Supply this option once per signed run directory (3 to 31 repetitions).
    #[arg(long, required = true)]
    run: Vec<PathBuf>,
    /// Minimum meaningful absolute p95 increase, in microseconds.
    #[arg(long, default_value_t = 1000)]
    floor_us: u32,
    /// Minimum meaningful relative p95 increase in basis points.
    #[arg(long, default_value_t = 2000)]
    relative_bps: u32,
}

fn median(mut v: Vec<i128>) -> i128 {
    v.sort_unstable();
    let n = v.len();
    (v[(n - 1) / 2] + v[n / 2]) / 2
}
fn mad(v: &[i128], m: i128) -> i128 {
    median(v.iter().map(|x| (x - m).abs()).collect())
}
fn ranks(w: &Window) -> [i128; 3] {
    let mut us = w.us.clone();
    us.sort_unstable();
    [50, 95, 99].map(|p| i128::from(us[(p * us.len()).div_ceil(100) - 1]))
}
type Pair = ([i128; 3], [i128; 3]);
fn summarize(pairs: &[Pair], floor: u32, relative: u32) -> serde_json::Value {
    let before = [0, 1, 2].map(|i| median(pairs.iter().map(|p| p.0[i]).collect()));
    let after = [0, 1, 2].map(|i| median(pairs.iter().map(|p| p.1[i]).collect()));
    let b: Vec<_> = pairs.iter().map(|p| p.0[1]).collect();
    let deltas: Vec<_> = pairs.iter().map(|p| p.1[1] - p.0[1]).collect();
    let center = median(deltas.clone());
    let base_mad = mad(&b, before[1]);
    let delta_mad = mad(&deltas, center);
    let tolerance = i128::from(floor).max((before[1] * i128::from(relative) + 9999) / 10000);
    let noise = 3 * base_mad.max(delta_mad);
    let limit = tolerance.max(noise);
    let exceeded = deltas.iter().filter(|d| **d > limit).count();
    let state = if center > limit && exceeded * 3 >= 2 * pairs.len() {
        "regression"
    } else if noise > tolerance || center > tolerance || exceeded > 0 {
        "unstable"
    } else {
        "within_tolerance"
    };
    json!({"baseline_us":before,"post_us":after,"paired_delta_us":deltas,"median_delta_us":center,
        "baseline_mad_us":base_mad,"delta_mad_us":delta_mad,"tolerance_us":tolerance,
        "threshold_us":limit,"exceeded":exceeded,"state":state})
}

pub fn run(args: Args, code: &mut u8) -> Result<u8> {
    ensure!((3..=31).contains(&args.run.len()));
    let input = experiment::Inputs::load(&args.plan)?;
    let w = input.plan.workload.as_ref().context("workload required")?;
    ensure!(!w.profile_keys.is_empty() && input.plan.samples >= input.plan.policy.min_samples);
    *code = 3;
    let store = pcp_sign::load_trust_store(&args.pubkey)?;
    let mut hashes = BTreeSet::new();
    let mut ids = BTreeSet::new();
    let mut groups: BTreeMap<String, Vec<Pair>> = BTreeMap::new();
    let mut identity = None;
    let mut verdicts = vec![];
    let mut manifests = vec![];
    for folder in args.run {
        let raw = experiment::read(&folder.join("manifest.sha256"), 65)?;
        let pin = std::str::from_utf8(&raw)?.trim_end_matches('\n');
        let (e, m, h) = bundle::load_with_digests(&folder.join("evidence.pcpe"), Some(pin))?;
        let sig = pcp_sign::load_signature(&folder.join("evidence.sig"))?;
        let key = store.verify_evidence(&sig, &m, &h)?;
        bundle::bind(&input, &e, args.pg, false)?;
        ensure!(hashes.insert(m.clone()) && pcp_spec::known_engine(&e.engine, "1.3.0"));
        if let Some(r) = &e.runtime {
            ensure!(ids.insert(r.run_id.clone()));
        }
        let mut runtime = serde_json::to_value(&e.runtime)?;
        if let Some(o) = runtime.as_object_mut() {
            o.remove("run_id");
        }
        let this =
            json!({"engine":e.engine,"postgres":e.postgres,"runtime":runtime,"key_id":key.key_id});
        ensure!(&this == identity.get_or_insert(this.clone()));
        ensure!(e.analysis.as_ref().is_some_and(|a| {
            a.profiles
                .iter()
                .all(|r| r.before.is_some() && r.after.is_some())
        }));
        let report = pcp_policy::evaluate(&e, &e.policy);
        ensure!(
            report
                .checks
                .iter()
                .all(|c| c.status != Status::Inconclusive)
        );
        for case in &e.workload.context("missing workload")?.cases {
            for t in [&case.baseline, &case.post] {
                ensure!(
                    !t.window.truncated
                        && t.window.errors == 0
                        && t.window.us.len() == e.samples as usize
                        && t.window.us.iter().all(|&u| u <= 120_000_000)
                );
            }
            let base = ranks(&case.baseline.window);
            ensure!(base[1] > 0);
            groups
                .entry(case.id.clone())
                .or_default()
                .push((base, ranks(&case.post.window)));
        }
        manifests.push(m);
        verdicts.push(report.verdict);
    }
    let results: BTreeMap<_, _> = groups
        .into_iter()
        .map(|(id, p)| (id, summarize(&p, args.floor_us, args.relative_bps)))
        .collect();
    let exit = if results.values().any(|p| p["state"] == "regression")
        || verdicts.contains(&Status::Fail)
    {
        1
    } else if results.values().any(|p| p["state"] == "unstable") {
        3
    } else {
        0
    };
    println!(
        "{}",
        json!({"schema":"pgchangeproof.calibration/1","diagnostic_only":true,"identity":identity,
        "input_sha256":input.digest,"clients":w.clients,"samples_per_window":input.plan.samples,
        "floor_us":args.floor_us,"relative_bps":args.relative_bps,"manifests":manifests,"recorded_verdicts":verdicts,
        "percentiles":[50,95,99],"probes":results,"exit":exit})
    );
    Ok(exit)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn trial(after: i128) -> Pair {
        ([100; 3], [after; 3])
    }
    #[test]
    fn nearest_rank_tail() {
        let w = Window {
            us: (1..=100).rev().collect(),
            ..Default::default()
        };
        assert_eq!(ranks(&w), [50, 95, 99]);
    }
    #[test]
    fn median_even_and_negative() {
        assert_eq!(median(vec![-4, -8, 0, 10]), -2);
        assert_eq!(mad(&[0, 0, 100], 0), 0);
    }
    #[test]
    fn isolated_spike_is_not_a_sustained_regression() {
        let s = summarize(&[trial(100), trial(100), trial(5000)], 10, 2000);
        assert_eq!(s["state"], "unstable");
    }
    #[test]
    fn threshold_is_inclusive() {
        assert_eq!(
            summarize(&[trial(120); 3], 1, 2000)["state"],
            "within_tolerance"
        );
        assert_eq!(summarize(&[trial(121); 3], 1, 2000)["state"], "regression");
        assert_eq!(
            summarize(&[trial(121); 3], 50, 2000)["state"],
            "within_tolerance"
        );
    }
    #[test]
    fn unstable_baseline_is_reported() {
        let p = [trial(100), ([200; 3], [200; 3]), ([300; 3], [300; 3])];
        assert_eq!(summarize(&p, 1, 2000)["state"], "unstable");
    }
}
