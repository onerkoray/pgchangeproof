//! Closed-loop probes. All sessions belong to the disposable clusters.
use crate::{check_cancel, cluster::Cluster, migration};
use anyhow::{Context, Result, ensure};
use pcp_spec::*;
use postgres::{Client, Statement};
use std::{
    sync::{
        Barrier,
        atomic::{AtomicBool, Ordering},
        mpsc,
    },
    thread,
    time::{Duration, Instant},
};
type Session = (Client, Vec<Statement>, i32);
fn micros(t: Instant) -> u64 {
    t.elapsed().as_micros() as u64
}
fn key(seed: u64, seq: u64, keys: u32) -> i32 {
    let mut v = seed.wrapping_add(seq.wrapping_mul(0x9e3779b97f4a7c15));
    v = (v ^ (v >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    v = (v ^ (v >> 27)).wrapping_mul(0x94d049bb133111eb);
    1 + ((v ^ (v >> 31)) % u64::from(keys)) as i32
}
fn prepare(
    cluster: &Cluster,
    db: &str,
    sql: &[String],
    w: &Workload,
    keys: u32,
    warm: bool,
) -> Result<Vec<Session>> {
    let mut clients = Vec::new();
    for id in 0..w.clients {
        let mut c = cluster.connect(db, "probe")?;
        c.batch_execute(&format!(
            "SET statement_timeout={}; SET default_transaction_read_only=on",
            w.query_timeout_ms
        ))?;
        let row=c.query_one("SELECT pg_backend_pid(),current_user='probe' AND current_setting('transaction_read_only')='on'",&[])?;
        ensure!(row.get::<_, bool>(1));
        let mut stmts = vec![];
        for q in sql {
            let stmt = c.prepare(q)?;
            if warm {
                for i in 0..w.warmup {
                    check_cancel()?;
                    let k = key(w.seed, u64::from(i * w.clients + id), keys);
                    let _: i64 = c.query_one(&stmt, &[&k])?.try_get(0)?;
                }
            }
            stmts.push(stmt)
        }
        clients.push((c, stmts, row.get(0)));
    }
    Ok(clients)
}
struct Run<'a> {
    w: &'a Workload,
    samples: u32,
    keys: u32,
    gate: Barrier,
    running: AtomicBool,
    during: bool,
    start: Instant,
}
impl<'a> Run<'a> {
    fn new(w: &'a Workload, p: &Plan, during: bool) -> Self {
        Self {
            w,
            samples: p.samples,
            keys: p.keys,
            gate: Barrier::new(w.clients as usize),
            running: AtomicBool::new(true),
            during,
            start: Instant::now(),
        }
    }
    fn reader(
        &self,
        (mut c, stmts, _): Session,
        id: u32,
        ready: Option<mpsc::Sender<()>>,
    ) -> Result<(Vec<Traffic>, Client)> {
        let mut out: Vec<_> = (0..stmts.len())
            .map(|_| Traffic {
                attempts: vec![0],
                ..Default::default()
            })
            .collect();
        self.gate.wait();
        let mut seq = id;
        let limit = if self.during { 40000 } else { self.samples };
        while seq < limit {
            if !self.running.load(Ordering::Acquire) {
                break;
            }
            if self.start.elapsed() >= Duration::from_millis(self.w.deadline_ms.into()) {
                break;
            }
            let k = key(self.w.seed, seq.into(), self.keys);
            let offset = (self.w.seed.wrapping_add(seq as u64) % stmts.len() as u64) as usize;
            for n in 0..stmts.len() {
                if !self.running.load(Ordering::Acquire)
                    || self.start.elapsed() >= Duration::from_millis(self.w.deadline_ms.into())
                {
                    break;
                }
                check_cancel()?;
                let ix = (n + offset) % stmts.len();
                let t = Instant::now();
                let r = c
                    .query_one(&stmts[ix], &[&k])
                    .and_then(|row| row.try_get::<_, i64>(0));
                let x = &mut out[ix];
                x.attempts[0] += 1;
                match r {
                    Ok(_) => x.window.us.push(micros(t)),
                    Err(e) => {
                        x.window.errors += 1;
                        if e.code().is_some_and(|s| s.code() == "57014") {
                            x.timeouts += 1
                        }
                    }
                }
            }
            if seq == id
                && let Some(tx) = &ready
            {
                ensure!(
                    out.iter().all(|x| !x.window.us.is_empty()),
                    "startup barrier"
                );
                tx.send(())?;
            }
            seq += self.w.clients;
            if self.during {
                thread::sleep(Duration::from_millis(2))
            }
        }
        if self.during && self.running.load(Ordering::Acquire) {
            for x in &mut out {
                x.window.truncated = true
            }
        }
        // Keep every session alive through the final pg_stat_activity snapshot.
        Ok((out, c))
    }
    fn combine(&self, results: Vec<(Vec<Traffic>, Client)>) -> Vec<Traffic> {
        let elapsed = micros(self.start);
        let mut out: Vec<Traffic> = (0..results[0].0.len())
            .map(|_| Traffic {
                duration_us: elapsed,
                ..Default::default()
            })
            .collect();
        for (client, _) in results {
            for (x, part) in out.iter_mut().zip(client) {
                x.attempts.extend(part.attempts);
                x.timeouts += part.timeouts;
                x.window.us.extend(part.window.us);
                x.window.errors += part.window.errors;
                x.window.truncated |= part.window.truncated;
            }
        }
        if !self.during {
            for x in &mut out {
                x.unissued = self.samples - x.attempts.iter().sum::<u32>();
                x.window.truncated = x.unissued > 0;
            }
        }
        out
    }
}
fn steady(
    db: &Cluster,
    name: &str,
    sql: &[String],
    p: &Plan,
    w: &Workload,
) -> Result<Vec<Traffic>> {
    let sessions = prepare(db, name, sql, w, p.keys, true)?;
    let run = Run::new(w, p, false);
    thread::scope(|scope| {
        let handles: Vec<_> = sessions
            .into_iter()
            .enumerate()
            .map(|(i, c)| {
                let r = &run;
                scope.spawn(move || r.reader(c, i as u32, None))
            })
            .collect();
        let results = handles
            .into_iter()
            .map(|h| h.join().map_err(|_| anyhow::anyhow!("reader"))?)
            .collect::<Result<_>>()?;
        Ok(run.combine(results))
    })
}
struct Observation {
    locks: Locks,
    waits: Vec<Wait>,
    missed: u64,
}
fn observe(
    mut c: Client,
    pids: &[i32],
    writer: i32,
    run: &Run<'_>,
    tx: mpsc::Sender<()>,
) -> Result<Observation> {
    let mut l = Locks::default();
    let mut waits: Vec<_> = (1..=pids.len())
        .map(|n| Wait {
            reader: n as u32,
            ..Default::default()
        })
        .collect();
    let query=c.prepare("SELECT a.pid,pg_blocking_pids(a.pid),l.mode,l.locktype,
 CASE WHEN l.relation=to_regclass('public.accounts') THEN 'accounts' WHEN l.relation=to_regclass('public.orders') THEN 'orders' ELSE NULL END,
 a.wait_event_type, (extract(epoch from clock_timestamp()-l.waitstart)*1000000)::bigint
 FROM pg_stat_activity a LEFT JOIN pg_locks l ON a.pid=l.pid AND NOT l.granted WHERE a.pid=ANY($1::int[])")?;
    let mut last = Instant::now();
    let mut missed = 0;
    loop {
        let rows = c.query(&query, &[&pids])?;
        let gap = micros(last);
        last = Instant::now();
        l.polls += 1;
        l.max_gap_us = l.max_gap_us.max(gap);
        missed += (gap / (1000 * u64::from(run.w.poll_ms))).saturating_sub(1);
        if rows.len() != pids.len() {
            l.unknown = true;
        }
        let mut blocked = false;
        for row in rows {
            let pid: i32 = row.get(0);
            let edges: Vec<i32> = row.get(1);
            if edges.is_empty() {
                if row.get::<_, Option<String>>(2).is_some() {
                    l.unknown = true
                }
                continue;
            }
            if edges.iter().any(|&v| v != writer) {
                l.unknown = true
            }
            if !edges.contains(&writer) {
                continue;
            }
            let ix = pids
                .iter()
                .position(|&v| v == pid)
                .context("unknown reader")?;
            let x = &mut waits[ix];
            x.writer_polls += 1;
            blocked = true;
            if let Some(us) = row.get::<_, Option<i64>>(6).filter(|v| *v >= 0) {
                if us as u64 >= x.max_us {
                    x.max_us = us as u64;
                    x.mode = row.get(2);
                    x.kind = row.get(3);
                    x.relation = row.get(4);
                    x.event = row.get(5);
                }
                l.max_wait_us = l.max_wait_us.max(us as u64);
            } else {
                l.unknown = true
            }
        }
        if blocked {
            l.blocked_polls += 1
        }
        if l.polls == 1 {
            tx.send(())?
        }
        if !run.running.load(Ordering::Acquire) {
            break;
        }
        thread::sleep(Duration::from_millis(run.w.poll_ms.into()));
    }
    Ok(Observation {
        locks: l,
        waits,
        missed,
    })
}
pub struct Measurements {
    pub journal: Journal,
    pub elapsed: u64,
    pub locks: Locks,
    pub data: LoadEvidence,
}
pub fn execute(
    base: &Cluster,
    db: &Cluster,
    p: &Plan,
    w: &Workload,
    sql: &[String],
    steps: &[String],
) -> Result<Measurements> {
    let before = steady(base, "base", sql, p, w)?;
    let sessions = prepare(db, "candidate", sql, w, p.keys, false)?;
    let pids: Vec<_> = sessions.iter().map(|c| c.2).collect();
    let mut writer = db.connect("candidate", "builder")?;
    let wid = writer.query_one("SELECT pg_backend_pid()", &[])?.get(0);
    let mut observer = db.connect("candidate", "bootstrap")?;
    observer.batch_execute("SET statement_timeout=3000")?;
    let run = Run::new(w, p, true);
    let (journal, elapsed, obs, during) = thread::scope(|scope| -> Result<_> {
        let (tx, rx) = mpsc::channel();
        let r = &run;
        let workers: Vec<_> = sessions
            .into_iter()
            .enumerate()
            .map(|(i, c)| {
                let t = tx.clone();
                scope.spawn(move || r.reader(c, i as u32, Some(t)))
            })
            .collect();
        let sampler = scope.spawn(|| observe(observer, &pids, wid, r, tx));
        let result = (|| -> Result<_> {
            for _ in 0..=w.clients {
                rx.recv_timeout(Duration::from_secs(8))
                    .context("startup barrier")?
            }
            let t = Instant::now();
            let j = migration::execute(
                &mut writer,
                steps,
                p.execution.clone().context("execution")?,
            )?;
            let us = micros(t);
            thread::sleep(Duration::from_millis(w.cooldown_ms.into()));
            Ok((j, us))
        })();
        run.running.store(false, Ordering::Release);
        let parts = workers
            .into_iter()
            .map(|h| h.join().map_err(|_| anyhow::anyhow!("reader"))?)
            .collect::<Result<_>>()?;
        let obs = sampler.join().map_err(|_| anyhow::anyhow!("observer"))??;
        let (j, us) = result?;
        Ok((j, us, obs, run.combine(parts)))
    })?;
    drop(writer);
    let post = if journal.failure.is_none() {
        steady(db, "candidate", sql, p, w)?
    } else {
        (0..sql.len())
            .map(|_| Traffic {
                attempts: vec![0; w.clients as usize],
                ..Default::default()
            })
            .collect()
    };
    let cases = before
        .into_iter()
        .zip(during)
        .zip(post)
        .enumerate()
        .map(|(i, ((baseline, during), post))| Series {
            id: if i == 0 {
                "primary".into()
            } else {
                w.extra[i - 1].id.clone()
            },
            baseline,
            during,
            post,
        })
        .collect();
    let data = LoadEvidence {
        clients: w.clients,
        seed: w.seed,
        poll_ms: w.poll_ms,
        missed_ticks: obs.missed,
        waits: obs.waits,
        cases,
    };
    ensure!(data.valid(p.samples, journal.failure.is_none()));
    Ok(Measurements {
        journal,
        elapsed,
        locks: obs.locks,
        data,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stable_seeded_partition() {
        let expected: Vec<_> = (0..120).map(|i| key(42, i, 1000)).collect();
        for clients in 1..=8 {
            let mut observed = vec![0; 120];
            for id in 0..clients {
                for n in (id..120).step_by(clients) {
                    observed[n] = key(42, n as u64, 1000)
                }
            }
            assert_eq!(observed, expected);
        }
        assert!(expected.iter().all(|k| (1..=1000).contains(k)));
        assert_ne!(key(42, 1, 1000), key(43, 1, 1000));
    }
}
