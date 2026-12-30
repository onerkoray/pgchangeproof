//! Deterministic policy evaluation. No database access.
use Status::*;
use pcp_spec::*;
pub fn p95(w: &Window, min: u32) -> Option<u64> {
    if w.us.is_empty() || w.us.len() < (min as usize) {
        return None;
    }
    let mut a = w.us.clone();
    a.sort_unstable();
    Some(a[(95 * a.len()).div_ceil(100) - 1])
}
fn flag(b: bool) -> Status {
    if b { Pass } else { Fail }
}
pub fn compare(d: Option<&Diff>) -> Status {
    match d {
        None => Inconclusive,
        Some(x) if !x.compared || x.source_rows == 0 => Inconclusive,
        Some(x) => flag(
            x.same_columns
                && x.source_rows == x.target_rows
                && x.changed == 0
                && x.missing == 0
                && x.added == 0,
        ),
    }
}
pub fn verdict(values: impl Iterator<Item = Status>) -> Status {
    let mut status = None;
    for s in values {
        if s == Fail {
            return Fail;
        }
        if s == Inconclusive || status.is_none() {
            status = Some(s)
        }
    }
    status.unwrap_or(Inconclusive)
}
pub fn lock_status(l: &Locks, p: &Policy) -> Status {
    if l.max_wait_us > u64::from(p.max_wait_ms) * 1000 {
        Fail
    } else if l.polls < 2 || l.unknown || l.max_gap_us > 250_000 {
        Inconclusive
    } else {
        Pass
    }
}
pub fn regression(base: Option<u64>, post: Option<u64>, limit: Option<u32>) -> Status {
    match (base, post, limit) {
        (Some(a), Some(b), Some(cap)) if a > 0 => {
            flag(u128::from(b) * 10000 <= u128::from(a) * (10000 + u128::from(cap)))
        }
        _ => Inconclusive,
    }
}
pub fn inverse_status(a: &Analysis, r: &Inverse) -> Status {
    if r.sqlstate.is_some() || a.before.digest != r.schema_sha256 {
        return Fail;
    }
    verdict(
        r.assertions
            .iter()
            .map(|v| v.map_or(Inconclusive, flag))
            .chain([compare(r.protected_rows.as_ref())]),
    )
}
pub fn evaluate(e: &Evidence, p: &Policy) -> Report {
    let mut checks = vec![];
    let mut add = |rule: &str, status, detail: String| {
        checks.push(Finding {
            rule: rule.into(),
            status,
            detail,
        })
    };
    let migrated = e.migration_sqlstate.is_none();
    add(
        "migration",
        flag(migrated),
        e.migration_sqlstate
            .as_ref()
            .map(|s| format!("SQLSTATE {s}"))
            .unwrap_or_else(|| "Committed".into()),
    );
    if let Some(j) = &e.journal {
        let phase = j
            .failure
            .as_ref()
            .map(|f| format!(", {:?} at step {}", f.phase, f.at))
            .unwrap_or_default();
        add(
            "execution",
            flag(migrated),
            format!(
                "{} of {} committed, {}{}",
                j.committed(),
                j.steps.len(),
                j.outcome(),
                phase
            ),
        );
    }
    add(
        "contract_coverage",
        if e.contracts.is_empty()
            || e.contracts
                .iter()
                .any(|c| c.before.is_none() || c.after.is_none() || c.restored.is_none())
        {
            Inconclusive
        } else {
            Pass
        },
        format!("{} required assertions", e.contracts.len()),
    );
    for c in &e.contracts {
        let result = match (c.before, c.after, c.restored) {
            (Some(true), Some(false), _) | (_, _, Some(false)) => Fail,
            (Some(true), Some(true), Some(true)) => Pass,
            _ => Inconclusive,
        };
        let val = |v| match v {
            Some(true) => "true",
            Some(false) => "false",
            None => "unknown",
        };
        add(
            &format!("contract.{}", c.id),
            result,
            format!(
                "before {}, after {}, restored {}",
                val(c.before),
                val(c.after),
                val(c.restored)
            ),
        );
    }
    for (rule, d) in [
        ("protected_rows", e.delta.as_ref()),
        ("fresh_restore", Some(&e.restoration)),
    ] {
        add(
            rule,
            compare(d),
            d.map(|v| {
                format!(
                    "{} to {} rows, {} changed, {} missing, {} added, column coverage {}",
                    v.source_rows, v.target_rows, v.changed, v.missing, v.added, v.same_columns
                )
            })
            .unwrap_or_else(|| "Unavailable".into()),
        );
    }
    if let Some(load) = &e.workload {
        for case in &load.cases {
            for (name, t) in [
                ("baseline", &case.baseline),
                ("during", &case.during),
                ("post", &case.post),
            ] {
                let w = &t.window;
                let q = p95(w, p.min_samples);
                let status = if w.errors > 0 {
                    if name == "baseline" {
                        Inconclusive
                    } else {
                        Fail
                    }
                } else if w.truncated || t.unissued > 0 || t.attempts.contains(&0) {
                    Inconclusive
                } else if name == "during" {
                    Pass
                } else if w.us.len() != e.samples as usize || q.is_none() {
                    Inconclusive
                } else if name == "post" {
                    flag(q.unwrap_or_default() <= p.max_post_p95_us.into())
                } else {
                    Pass
                };
                add(
                    &format!("workload.{}.{name}", case.id),
                    status,
                    format!(
                        "{} ok, {} errors ({} canceled), {} unissued, p95 {} us",
                        w.us.len(),
                        w.errors,
                        t.timeouts,
                        t.unissued,
                        q.map(|v| v.to_string()).unwrap_or_else(|| "unknown".into())
                    ),
                );
            }
            let valid = |t: &Traffic| {
                if t.window.truncated || t.window.errors > 0 || t.unissued > 0 {
                    None
                } else {
                    p95(&t.window, p.min_samples)
                }
            };
            let (b, a) = (valid(&case.baseline), valid(&case.post));
            let delta = match (b, a) {
                (Some(x), Some(y)) if x > 0 => format!(
                    "{:+} bps",
                    (i128::from(y) - i128::from(x)) * 10000 / i128::from(x)
                ),
                _ => "unknown".into(),
            };
            add(
                &format!("regression.{}", case.id),
                regression(b, a, p.max_regression_bps),
                format!(
                    "p95 change {delta}, limit {} bps",
                    p.max_regression_bps
                        .map(|x| x.to_string())
                        .unwrap_or_else(|| "unspecified".into())
                ),
            );
        }
    } else {
        for (i, (name, w)) in [
            ("baseline", &e.baseline),
            ("during", &e.during),
            ("post", &e.post),
        ]
        .into_iter()
        .enumerate()
        {
            let q = p95(w, p.min_samples);
            let n = w.us.len();
            let status = if w.errors > 0 {
                if i == 0 { Inconclusive } else { Fail }
            } else if w.truncated {
                Inconclusive
            } else if i == 1 {
                if n == 0 { Inconclusive } else { Pass }
            } else if n != e.samples as usize || q.is_none() {
                Inconclusive
            } else if i == 2 {
                flag(q.unwrap_or_default() <= p.max_post_p95_us.into())
            } else {
                Pass
            };
            add(
                name,
                status,
                format!(
                    "{n} successful, {} errors, p95 {}",
                    w.errors,
                    q.map(|x| format!("{x} us"))
                        .unwrap_or_else(|| "unavailable".into())
                ),
            );
        }
    }
    let l = &e.locks;
    add(
        "reader_wait",
        lock_status(l, p),
        format!(
            "{} polls, {} blocked, max observed {} us, max gap {} us, limit {} ms",
            l.polls, l.blocked_polls, l.max_wait_us, l.max_gap_us, p.max_wait_ms
        ),
    );
    if let Some(a) = &e.analysis {
        add(
            "restore_schema",
            flag(a.restored_schema_sha256 == a.before.digest),
            "Fresh fixture catalog vs baseline".into(),
        );
        if let Some(expected) = &a.expected_schema_sha256 {
            add(
                "expected_schema",
                flag(a.after.digest == *expected),
                "Candidate vs reviewed catalog".into(),
            );
        }
        if let Some(inv) = &a.inverse {
            add(
                "inverse",
                inverse_status(a, inv),
                format!(
                    "{} inverse steps, schema equality {}, SQLSTATE {}",
                    inv.steps,
                    a.before.digest == inv.schema_sha256,
                    inv.sqlstate.as_deref().unwrap_or("none")
                ),
            );
        }
    }
    let verdict = verdict(checks.iter().map(|c| c.status));
    Report {
        schema: "pgchangeproof.report/0".into(),
        policy: p.clone(),
        verdict,
        checks,
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn nearest_rank() {
        let w = Window {
            us: (1..=101).rev().collect(),
            errors: 0,
            truncated: false,
        };
        assert_eq!(p95(&w, 100), Some(96));
        assert_eq!(p95(&w, 102), None);
        assert_eq!(p95(&Window::default(), 0), None)
    }
    #[test]
    fn precedence() {
        assert_eq!(verdict([Inconclusive, Fail, Pass].into_iter()), Fail);
        assert_eq!(verdict([Inconclusive, Pass].into_iter()), Inconclusive);
        assert_eq!(verdict([].into_iter()), Inconclusive)
    }
    #[test]
    fn gaps() {
        let p = Policy {
            max_regression_bps: None,
            max_wait_ms: 100,
            max_post_p95_us: 100,
            min_samples: 100,
        };
        let mut l = Locks {
            polls: 2,
            max_gap_us: 250001,
            ..Default::default()
        };
        assert_eq!(lock_status(&l, &p), Inconclusive);
        l.max_wait_us = 100001;
        assert_eq!(lock_status(&l, &p), Fail);
        l.max_gap_us = 20000;
        l.max_wait_us = 100000;
        assert_eq!(lock_status(&l, &p), Pass)
    }
    #[test]
    fn coverage() {
        assert_eq!(compare(None), Inconclusive);
        assert_eq!(compare(Some(&Diff::default())), Inconclusive);
        let d = Diff {
            source_rows: 2,
            target_rows: 2,
            changed: 2,
            same_columns: true,
            compared: true,
            ..Default::default()
        };
        assert_eq!(compare(Some(&d)), Fail)
    }
}

#[cfg(test)]
mod regression_tests {
    use super::*;
    #[test]
    fn exact_basis_point_boundary() {
        assert_eq!(regression(Some(100), Some(120), Some(2000)), Pass);
        assert_eq!(regression(Some(100), Some(121), Some(2000)), Fail);
        assert_eq!(regression(Some(100000), Some(120001), Some(2000)), Fail);
        assert_eq!(regression(Some(100), Some(99), Some(0)), Pass);
    }
    #[test]
    fn no_denominator_or_budget_never_passes() {
        for (b, a, k) in [
            (Some(0), Some(0), Some(0)),
            (None, Some(2), Some(1)),
            (Some(1), None, Some(1)),
            (Some(10), Some(11), None),
        ] {
            assert_eq!(regression(b, a, k), Inconclusive)
        }
    }
    #[test]
    fn wide_products_do_not_overflow() {
        assert_eq!(
            regression(Some(u64::MAX), Some(u64::MAX), Some(u32::MAX)),
            Pass
        );
        assert_eq!(regression(Some(1), Some(u64::MAX), Some(u32::MAX)), Fail)
    }
    #[test]
    fn missing_lock_samples_do_not_hide_breach() {
        let p = Policy {
            max_regression_bps: Some(1000),
            min_samples: 100,
            max_post_p95_us: 1000,
            max_wait_ms: 100,
        };
        let mut l = Locks {
            polls: 3,
            unknown: true,
            max_wait_us: 100000,
            ..Default::default()
        };
        assert_eq!(lock_status(&l, &p), Inconclusive);
        l.max_wait_us += 1;
        assert_eq!(lock_status(&l, &p), Fail)
    }
}
