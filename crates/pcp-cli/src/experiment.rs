use crate::contracts::assertions;
use crate::{
    check_cancel,
    cluster::{Cluster, capture, cmd},
    hash,
};
use anyhow::{Context, Result, ensure};
use pcp_spec::*;
use postgres::Client;
use std::{
    fs,
    path::Path,
    sync::atomic::{AtomicBool, Ordering},
    thread,
    time::{Duration, Instant},
};
#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Inputs {
    pub plan: Plan,
    fixture: String,
    steps: Vec<String>,
    down: Vec<String>,
    queries: Vec<String>,
    post_queries: Vec<String>,
    probe: String,
    extra: Vec<String>,
    pub digest: String,
}
pub fn valid_id(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 63
        && s.bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}
pub fn read(f: &Path, cap: u64) -> Result<Vec<u8>> {
    let m = f.symlink_metadata()?;
    ensure!(m.is_file() && m.len() <= cap, "invalid file");
    Ok(fs::read(f)?)
}
impl Inputs {
    pub fn steps(&self) -> &[String] {
        &self.steps
    }
    pub fn load(path: &Path) -> Result<Self> {
        let data = read(path, 65536)?;
        let plan: Plan = serde_json::from_slice(&data)?;
        ensure!(
            (match (&*plan.schema, &plan.execution) {
                ("pgchangeproof.plan/0", None) => true,
                ("pgchangeproof.plan/2", Some(ex)) =>
                    ex.valid(plan.migration.len())
                        && plan
                            .workload
                            .as_ref()
                            .is_some_and(|w| w.valid(plan.samples))
                        && plan.policy.max_regression_bps.is_some(),
                ("pgchangeproof.plan/1", Some(ex)) => ex.valid(plan.migration.len()),
                _ => false,
            }) && plan.policy.valid()
                && (100..=10000).contains(&plan.samples)
                && (1..=1_000_000).contains(&plan.keys)
        );
        ensure!(
            (1..=16).contains(&plan.migration.len()) && (1..=32).contains(&plan.contracts.len())
        );
        ensure!(
            plan.table.strip_prefix("public.").is_some_and(valid_id)
                && !plan.columns.is_empty()
                && plan.columns.iter().all(|x| valid_id(x))
        );
        let mut ids = std::collections::HashSet::new();
        ensure!(
            plan.contracts
                .iter()
                .all(|c| valid_id(&c.id) && ids.insert(c.id.clone()))
        );
        if plan.schema != "pgchangeproof.plan/2" {
            ensure!(
                plan.workload.is_none()
                    && plan.contracts.iter().all(|c| c.expected.is_none())
                    && plan.policy.max_regression_bps.is_none()
            );
        }
        ensure!(
            plan.contracts
                .iter()
                .all(|c| c.expected.as_ref().is_none_or(Scalar::valid))
        );
        let root = path.canonicalize()?.parent().context("root")?.to_owned();
        let mut hashes = hash(&data);
        let mut load = |name: &str| -> Result<String> {
            ensure!(
                !name.is_empty()
                    && Path::new(name)
                        .components()
                        .all(|c| matches!(c, std::path::Component::Normal(_))),
                "unsafe path"
            );
            let f = root.join(name);
            ensure!(f.canonicalize()?.starts_with(&root));
            let b = read(&f, 1_048_576)?;
            hashes.push_str(&hash(&b));
            let s = String::from_utf8(b)?;
            ensure!(!s.trim().is_empty());
            Ok(s)
        };
        let fixture = load(&plan.fixture)?;
        let probe = load(&plan.probe)?;
        let steps: Vec<String> = plan
            .migration
            .iter()
            .map(|x| load(x))
            .collect::<Result<_>>()?;
        let queries: Vec<String> = plan
            .contracts
            .iter()
            .map(|c| load(&c.file))
            .collect::<Result<_>>()?;
        let post_queries = plan
            .contracts
            .iter()
            .zip(&queries)
            .map(|(c, sql)| match &c.after_file {
                Some(file) => load(file),
                None => Ok(sql.clone()),
            })
            .collect::<Result<Vec<_>>>()?;
        let mut extra = Vec::new();
        if let Some(w) = &plan.workload {
            ensure!(
                w.profile_keys.len() <= 3
                    && w.profile_keys.windows(2).all(|k| k[0] < k[1])
                    && w.profile_keys.iter().all(|k| (1..=plan.keys).contains(k))
            );
            let mut names = std::collections::HashSet::from(["primary"]);
            for q in &w.extra {
                ensure!(valid_id(&q.id) && names.insert(&q.id));
                extra.push(load(&q.file)?)
            }
            for sql in queries
                .iter()
                .chain(&post_queries)
                .chain(&extra)
                .chain([&probe])
            {
                ensure!(
                    sql.split_whitespace()
                        .next()
                        .is_some_and(|x| x.eq_ignore_ascii_case("SELECT"))
                );
            }
        }
        ensure!(
            plan.expected_schema_sha256
                .as_deref()
                .is_none_or(crate::analysis::digest)
        );
        let down = match &plan.rollback {
            None => Vec::new(),
            Some(files) => {
                ensure!((1..=16).contains(&files.len()));
                files.iter().map(|f| load(f)).collect::<Result<Vec<_>>>()?
            }
        };
        // Narrow syntax guard only. All scripts still require human review.
        for step in steps.iter().chain(&down) {
            ensure!(
                !step
                    .lines()
                    .any(|line| line.trim_start().starts_with(char::from(92)))
                    && !step.contains(char::from(0)),
                "unsupported client directive"
            );
            let verb = step
                .split_whitespace()
                .next()
                .unwrap_or_default()
                .to_ascii_uppercase();
            ensure!(
                matches!(
                    verb.as_str(),
                    "ALTER"
                        | "CREATE"
                        | "DROP"
                        | "INSERT"
                        | "UPDATE"
                        | "DELETE"
                        | "LOCK"
                        | "SELECT"
                        | "TRUNCATE"
                ),
                "unsupported statement"
            );
        }
        Ok(Self {
            down,
            post_queries,
            plan,
            fixture,
            steps,
            queries,
            probe,
            extra,
            digest: hash(hashes.as_bytes()),
        })
    }
}
fn micros(start: Instant) -> u64 {
    start.elapsed().as_micros() as u64
}
fn window(
    c: &mut Client,
    sql: &str,
    keys: u32,
    count: u32,
    running: Option<(&AtomicBool, std::sync::mpsc::Sender<()>)>,
) -> Result<Window> {
    let mut w = Window::default();
    let start = Instant::now();
    let Ok(stmt) = c.prepare(sql) else {
        w.errors = 1;
        return Ok(w);
    };
    let warm = if running.is_none() { 10 } else { 0 };
    for i in 0..count + warm {
        check_cancel()?;
        if i > 0
            && running
                .as_ref()
                .is_some_and(|(r, _)| !r.load(Ordering::Acquire))
        {
            break;
        }
        if start.elapsed() > Duration::from_secs(20) {
            w.truncated = true;
            break;
        }
        let key = (i % keys + 1) as i32;
        let t = Instant::now();
        match c.query_one(&stmt, &[&key]) {
            Ok(row) if row.len() == 1 && row.try_get::<_, i64>(0).is_ok() => {
                if i >= warm {
                    w.us.push(micros(t))
                }
            }
            _ => {
                w.errors += 1;
                break;
            }
        }
        if let Some((_, tx)) = &running {
            if i == 0 {
                tx.send(())?;
            }
            thread::sleep(Duration::from_millis(2))
        }
    }
    if let Some((flag, _)) = running
        && flag.load(Ordering::Acquire)
        && w.us.len() == count as usize
    {
        w.truncated = true;
    }
    Ok(w)
}
fn observe(
    c: &mut Client,
    reader: i32,
    writer: i32,
    running: &AtomicBool,
    ready: std::sync::mpsc::Sender<()>,
) -> Result<Locks> {
    let mut l = Locks::default();
    let mut last = Instant::now();
    let query=c.prepare("SELECT $2::int = ANY(pg_blocking_pids($1::int)), (SELECT greatest(0, (extract(epoch from clock_timestamp()-waitstart)*1000000)::bigint) FROM pg_locks WHERE pid=$1 AND NOT granted AND waitstart IS NOT NULL LIMIT 1)")?;
    loop {
        let row = c.query_one(&query, &[&reader, &writer])?;
        l.polls += 1;
        l.max_gap_us = l.max_gap_us.max(micros(last));
        last = Instant::now();
        if row.get::<_, bool>(0) {
            l.blocked_polls += 1;
            if let Some(us) = row.get::<_, Option<i64>>(1) {
                l.max_wait_us = l.max_wait_us.max(us as u64)
            } else {
                l.unknown = true
            }
        }
        if l.polls == 1 {
            ready.send(())?
        }
        if !running.load(Ordering::Acquire) {
            break;
        }
        thread::sleep(Duration::from_millis(10));
    }
    Ok(l)
}
fn pid(c: &mut Client) -> Result<i32> {
    Ok(c.query_one("SELECT pg_backend_pid()", &[])?.get(0))
}
pub fn run(i: &Inputs) -> Result<Evidence> {
    let version = capture(cmd("trueup").arg("--version"), &[0]).context("trueup missing")?;
    ensure!(version.trim_ascii() == b"trueup 0.8.2", "trueup version");
    let base = Cluster::start(&["base", "restored"]).context("provision")?;
    let s = Cluster::start(&["candidate"]).context("provision")?;
    let result = measure(&base, &s, i).context("experiment");
    let a = s.finish();
    let b = base.finish();
    a.and(b).context("teardown")?;
    check_cancel()?;
    result
}
fn measure(control_cluster: &Cluster, s: &Cluster, i: &Inputs) -> Result<Evidence> {
    let p = &i.plan;
    let mut base = control_cluster.connect("base", "builder")?;
    let pg = control_cluster.version(&mut base)?;
    ensure!(
        pg == s.version(&mut s.connect("candidate", "builder")?)?,
        "version mismatch"
    );
    base.batch_execute(&i.fixture)
        .context("synthetic fixture")?;
    control_cluster.grant("base")?;
    let dump = control_cluster.dump().context("dump")?;
    s.restore(control_cluster, "candidate")
        .context("restore candidate")?;
    let mut reader = s.connect("candidate", "probe")?;
    let mut control = control_cluster.connect("base", "probe")?;
    let before = assertions(&mut control, &i.queries, &p.contracts);
    let pre = assertions(&mut reader, &i.queries, &p.contracts);
    if p.workload.is_some() {
        ensure!(before.iter().all(|v| *v == Some(true)), "baseline contract");
    }
    ensure!(before == pre, "initial state mismatch");
    ensure!(
        pcp_policy::compare(Some(
            &s.diff(control_cluster, "candidate", &p.table, &p.columns)
                .context("initial trueup")?
        )) == Status::Pass,
        "fixture comparison failed"
    );
    base.batch_execute("ANALYZE")?;
    s.connect("candidate", "builder")?
        .batch_execute("ANALYZE")?;
    let baseline_catalog =
        crate::analysis::snapshot(&mut control_cluster.connect("base", "probe")?)?;
    ensure!(
        baseline_catalog.digest
            == crate::analysis::snapshot(&mut s.connect("candidate", "probe")?)?.digest,
        "initial catalog mismatch"
    );
    let plan_before = crate::analysis::explain(&mut s.connect("candidate", "probe")?, &i.probe);
    let mut profiles = vec![];
    if let Some(w) = &p.workload {
        for (id, sql) in std::iter::once(("primary", &i.probe)).chain(
            w.extra
                .iter()
                .zip(&i.extra)
                .map(|(q, s)| (q.id.as_str(), s)),
        ) {
            for (slot, k) in w.profile_keys.iter().enumerate() {
                let before = crate::analysis::measure(
                    &mut s.connect("candidate", "probe")?,
                    sql,
                    *k,
                    w.query_timeout_ms,
                );
                profiles.push(Profile {
                    probe: id.to_owned(),
                    slot,
                    before,
                    after: None,
                });
            }
        }
    }
    let (baseline, during, locks, mut journal, elapsed, workload) = if let Some(w) = &p.workload {
        let mut sql = vec![i.probe.clone()];
        sql.extend(i.extra.clone());
        let m = crate::load::execute(control_cluster, s, p, w, &sql, &i.steps)?;
        let first = &m.data.cases[0];
        (
            first.baseline.window.clone(),
            first.during.window.clone(),
            m.locks,
            m.journal,
            m.elapsed,
            Some(m.data),
        )
    } else {
        let baseline = window(&mut control, &i.probe, p.keys, p.samples, None)?;
        let mut writer = s.connect("candidate", "builder")?;
        let mut observer = s.connect("candidate", "bootstrap")?;
        observer.batch_execute("SET statement_timeout='2s'")?;
        let rid = pid(&mut reader)?;
        let wid = pid(&mut writer)?;
        let running = AtomicBool::new(true);
        let (during, locks, journal, elapsed) = thread::scope(|scope| -> Result<_> {
            let (tx, rx) = std::sync::mpsc::channel();
            let sampler = scope.spawn(|| observe(&mut observer, rid, wid, &running, tx));
            let (read_tx, read_rx) = std::sync::mpsc::channel();
            let workload = scope.spawn(|| {
                window(
                    &mut reader,
                    &i.probe,
                    p.keys,
                    10000,
                    Some((&running, read_tx)),
                )
            });
            let result = (|| -> Result<_> {
                rx.recv_timeout(Duration::from_secs(5))
                    .context("startup barrier")?;
                // Wait for a completed read before releasing the writer.
                read_rx
                    .recv_timeout(Duration::from_secs(5))
                    .context("startup barrier")?;
                let t = Instant::now();
                let journal = crate::migration::execute(
                    &mut writer,
                    &i.steps,
                    p.execution
                        .clone()
                        .unwrap_or_else(|| Execution::atomic(i.steps.len())),
                )
                .context("migration session")?;
                Ok((journal, micros(t)))
            })();
            running.store(false, Ordering::Release);
            let w = workload.join().map_err(|_| anyhow::anyhow!("workload"))??;
            let l = sampler
                .join()
                .map_err(|_| anyhow::anyhow!("sampler"))?
                .context("lock observer")?;
            let (state, elapsed) = result?;
            Ok((w, l, state, elapsed))
        })?;
        drop(writer);
        (baseline, during, locks, journal, elapsed, None)
    };
    let sqlstate = journal.code().map(str::to_owned);
    if sqlstate.is_some() {
        let mut inspector = s.connect("candidate", "probe")?;
        let assertions = assertions(&mut inspector, &i.queries, &p.contracts);
        let protected_rows = s
            .diff(control_cluster, "candidate", &p.table, &p.columns)
            .ok();
        check_cancel()?;
        journal.recheck = Some(Recheck {
            assertions,
            protected_rows,
        });
    }
    ensure!(
        journal.valid(sqlstate.as_deref(), before.len()),
        "invalid migration journal"
    );
    let mut post = Window::default();
    let mut after = vec![None; before.len()];
    let mut delta = None;
    if sqlstate.is_none() {
        post = if let Some(w) = &workload {
            w.cases[0].post.window.clone()
        } else {
            window(&mut reader, &i.probe, p.keys, p.samples, None)?
        };
        after = assertions(&mut reader, &i.post_queries, &p.contracts);
        delta = Some(
            s.diff(control_cluster, "candidate", &p.table, &p.columns)
                .context("candidate trueup")?,
        );
    }
    let after_catalog = crate::analysis::snapshot(&mut s.connect("candidate", "probe")?)?;
    if let Some(w) = &p.workload {
        for (r, (sql, k)) in profiles.iter_mut().zip(
            std::iter::once(&i.probe)
                .chain(&i.extra)
                .flat_map(|sql| w.profile_keys.iter().map(move |k| (sql, *k))),
        ) {
            if journal.failure.is_none() {
                r.after = crate::analysis::measure(
                    &mut s.connect("candidate", "probe")?,
                    sql,
                    k,
                    w.query_timeout_ms,
                );
            }
        }
    }
    let plan_after = crate::analysis::explain(&mut s.connect("candidate", "probe")?, &i.probe);
    let inverse = if !i.down.is_empty() && sqlstate.is_none() {
        let inv = crate::migration::execute(
            &mut s.connect("candidate", "builder")?,
            &i.down,
            Execution::atomic(i.down.len()),
        )?;
        let mut inspector = s.connect("candidate", "probe")?;
        let state = crate::analysis::snapshot(&mut inspector)?;
        let assertions = assertions(&mut inspector, &i.queries, &p.contracts);
        let protected_rows = s
            .diff(control_cluster, "candidate", &p.table, &p.columns)
            .ok();
        let plan = crate::analysis::explain(&mut s.connect("candidate", "probe")?, &i.probe);
        Some(Inverse {
            steps: i.down.len(),
            sqlstate: inv.code().map(str::to_owned),
            schema_sha256: state.digest,
            assertions,
            protected_rows,
            plan,
        })
    } else {
        None
    };
    control_cluster
        .restore(control_cluster, "restored")
        .context("fresh restore")?;
    let restored = assertions(
        &mut control_cluster.connect("restored", "probe")?,
        &i.queries,
        &p.contracts,
    );
    let restoration = control_cluster
        .diff(control_cluster, "restored", &p.table, &p.columns)
        .context("restore trueup")?;
    let contracts = p
        .contracts
        .iter()
        .enumerate()
        .map(|(n, c)| Check {
            id: c.id.clone(),
            before: before[n],
            after: after[n],
            restored: restored[n],
        })
        .collect();
    let restored_schema_sha256 =
        crate::analysis::snapshot(&mut control_cluster.connect("restored", "probe")?)?.digest;
    Ok(Evidence {
        analysis: Some(Analysis {
            profiles,
            before: baseline_catalog,
            after: after_catalog,
            restored_schema_sha256,
            expected_schema_sha256: p.expected_schema_sha256.clone(),
            plan_before,
            plan_after,
            inverse,
            static_rules: crate::analysis::rules(i, env!("CARGO_PKG_VERSION")),
        }),
        schema: if workload.is_some() {
            ADVANCED
        } else {
            CURRENT
        }
        .into(),
        workload,
        journal: Some(journal),
        runtime: None,
        engine: env!("CARGO_PKG_VERSION").into(),
        postgres: pg,
        trueup: "0.8.2".into(),
        input_sha256: i.digest.clone(),
        dump_sha256: dump,
        policy: p.policy.clone(),
        samples: p.samples,
        migration_sqlstate: sqlstate,
        migration_us: elapsed,
        contracts,
        baseline,
        during,
        post,
        locks,
        delta,
        restoration,
    })
}
