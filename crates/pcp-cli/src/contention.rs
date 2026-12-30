//! Bounded concurrent transactions against a private, WAL-logged synthetic table.
use crate::{check_cancel, cluster::Cluster};
use anyhow::{Context, Result, ensure};
use postgres::{Client, Statement};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

#[derive(clap::Args)]
pub struct Args {
    #[arg(long,value_parser=clap::value_parser!(u16).range(16..=18))]
    pg: u16,
    #[arg(long,default_value_t=10_000_000,value_parser=clap::value_parser!(i32).range(100_000..=10_000_000))]
    rows: i32,
    #[arg(long,default_value_t=30,value_parser=clap::value_parser!(u32).range(3..=120))]
    hold_seconds: u32,
    #[arg(long,default_value_t=256,value_parser=clap::value_parser!(u32).range(32..=512))]
    operations: u32,
}
const READ: &str = "SELECT n FROM counters WHERE id=$1";
const WRITE: &str = "UPDATE counters SET n=n+1 WHERE id=$1 RETURNING n";
fn fetch(db: &mut Client, id: i32) -> Result<i32> {
    Ok(db.query_one(READ, &[&id])?.try_get(0)?)
}
fn increment(db: &mut Client, id: i32) -> Result<i32> {
    Ok(db.query_one(WRITE, &[&id])?.try_get(0)?)
}
fn pid(db: &mut Client) -> Result<i32> {
    Ok(db.query_one("SELECT pg_backend_pid()", &[])?.try_get(0)?)
}
fn micros(t: Instant) -> u64 {
    (t.elapsed().as_micros() as u64).max(1)
}
fn key(rows: i32, worker: usize, index: u32, round: u32) -> i32 {
    if index & 3 == 0 {
        return 11 + ((worker as u32 + index / 4 + round) % 32) as i32;
    }
    43 + ((worker as u64 * 104729 + u64::from(index) * 104743 + u64::from(round) * 1_000_003)
        % (rows - 42) as u64) as i32
}
fn setup(db: &mut Client, rows: i32) -> Result<i64> {
    db.batch_execute("SET statement_timeout='240s'; SET max_parallel_maintenance_workers=0;
        CREATE TABLE counters(id integer NOT NULL,n integer NOT NULL DEFAULT 0,payload text NOT NULL) WITH (fillfactor=90)")?;
    let inserted=db.execute("INSERT INTO counters(id,payload) SELECT i,repeat('x',32) FROM generate_series(1,$1::integer) i",&[&rows])?;
    ensure!(inserted == rows as u64);
    db.batch_execute("ALTER TABLE counters ADD PRIMARY KEY(id); ANALYZE counters")?;
    let size: i64 = db
        .query_one("SELECT pg_total_relation_size('counters')", &[])?
        .get(0);
    Ok(size)
}

struct Worker {
    db: Client,
    query: Statement,
    writer: bool,
}
impl Worker {
    fn new(server: &Cluster, writer: bool) -> Result<Self> {
        let mut db = server.connect("work", if writer { "builder" } else { "probe" })?;
        let query = db.prepare(if writer { WRITE } else { READ })?;
        fetch(&mut db, 11)?;
        Ok(Self { db, query, writer })
    }
}

fn wave(workers: &mut [Worker], args: &Args, round: u32) -> Result<Value> {
    let count = workers.len();
    thread::scope(|scope| -> Result<Value> {
        let (tx, rx) = mpsc::channel();
        let mut senders = vec![];
        let mut handles = vec![];
        for (id, w) in workers.iter_mut().enumerate() {
            let ready = tx.clone();
            let (go, start) = mpsc::channel::<Instant>();
            senders.push(go);
            handles.push(thread::Builder::new().spawn_scoped(scope,move||->Result<Value>{
                let mut latencies=Vec::with_capacity(args.operations as usize);
                ready.send(())?;
                let origin=start.recv_timeout(Duration::from_secs(12))?;
                let start_us=micros(origin);
                for i in 0..args.operations {
                    check_cancel()?;
                    let k=key(args.rows,id,i,round);
                    let t=Instant::now();
                    let value:i32=w.db.query_one(&w.query,&[&k])?.try_get(0)?;
                    ensure!(value>=i32::from(w.writer),"baseline contract");
                    latencies.push(micros(t));
                }
                let end_us=micros(origin);
                Ok(json!({"writer":w.writer,"start_us":start_us,"end_us":end_us,"us":latencies}))
            })?);
        }
        drop(tx);
        for _ in 0..count {
            rx.recv_timeout(Duration::from_secs(10))?;
        }
        let begin = Instant::now();
        for go in senders {
            go.send(begin)?;
        }
        let mut traces = Vec::new();
        for handle in handles {
            traces.push(handle.join().map_err(|_| anyhow::anyhow!("worker"))??);
        }
        let elapsed = micros(begin);
        let last_start = traces
            .iter()
            .filter_map(|x| x["start_us"].as_u64())
            .max()
            .context("start")?;
        let first_end = traces
            .iter()
            .filter_map(|x| x["end_us"].as_u64())
            .min()
            .context("end")?;
        ensure!(first_end > last_start, "startup barrier");
        Ok(json!({"elapsed_us":elapsed,"overlap_us":first_end-last_start,"workers":traces}))
    })
}

fn mixed(s: &Cluster, args: &Args, db: &mut Client) -> Result<(Vec<Value>, usize, i64)> {
    let mut expected = BTreeMap::new();
    let mut groups = vec![];
    for clients in [8, 32, 64] {
        for stride in [4, 2] {
            let mut workers = (0..clients)
                .map(|i| Worker::new(s, i % stride == 0))
                .collect::<Result<Vec<_>>>()?;
            let mut rounds = vec![];
            for r in 0..3 {
                rounds.push(wave(&mut workers, args, r)?);
                for id in (0..clients).step_by(stride) {
                    for i in 0..args.operations {
                        *expected.entry(key(args.rows, id, i, r)).or_insert(0_i32) += 1;
                    }
                }
            }
            groups.push(json!({"clients":clients,"writers":clients/stride,"rounds":rounds}));
        }
    }
    let actual = db.query("SELECT id,n FROM counters WHERE n<>0", &[])?;
    ensure!(actual.len() == expected.len(), "baseline contract");
    for row in actual {
        ensure!(
            expected.get(&row.get::<_, i32>(0)) == Some(&row.get::<_, i32>(1)),
            "baseline contract"
        );
    }
    let updates = expected.values().map(|&v| i64::from(v)).sum();
    Ok((groups, expected.len(), updates))
}

fn complete(mut db: Client, id: i32) -> Result<bool> {
    match increment(&mut db, id) {
        Ok(_) => {
            db.batch_execute("COMMIT")?;
            Ok(true)
        }
        Err(e)
            if e.downcast_ref::<postgres::Error>()
                .and_then(postgres::Error::code)
                .is_some_and(|c| c.code() == "40P01") =>
        {
            db.batch_execute("ROLLBACK")?;
            Ok(false)
        }
        Err(e) => Err(e),
    }
}

fn deadlock(s: &Cluster, db: &mut Client) -> Result<Value> {
    let mut a = s.connect("work", "builder")?;
    let mut b = s.connect("work", "builder")?;
    let before = fetch(db, 4)?;
    ensure!(fetch(db, 5)? == before);
    for (c, id) in [(&mut a, 4), (&mut b, 5)] {
        c.batch_execute("SET lock_timeout='6s'; BEGIN")?;
        increment(c, id)?;
    }
    let start = Instant::now();
    let (first, second) = thread::scope(|scope| -> Result<_> {
        let other = thread::Builder::new().spawn_scoped(scope, move || complete(b, 4))?;
        let x = complete(a, 5)?;
        Ok((
            x,
            other
                .join()
                .map_err(|_| anyhow::anyhow!("deadlock worker"))??,
        ))
    })?;
    ensure!(first != second);
    let wait = micros(start);
    let after = [fetch(db, 4)?, fetch(db, 5)?];
    ensure!(after == [before + 1; 2], "baseline contract");
    // Replay the entire aborted unit once in canonical lock order.
    db.batch_execute("BEGIN")?;
    increment(db, 4)?;
    increment(db, 5)?;
    db.batch_execute("COMMIT")?;
    let final_values = [fetch(db, 4)?, fetch(db, 5)?];
    ensure!(final_values == [before + 2; 2]);
    Ok(
        json!({"sqlstate":"40P01","commits":1,"victims":1,"resolution_us":wait,
           "before":before,"after_survivor":after,"after_retry":final_values}),
    )
}

fn timeout(db: &mut Client, sql: &str) -> Result<u64> {
    let start = Instant::now();
    let err = db
        .batch_execute(sql)
        .err()
        .context("expected lock timeout")?;
    ensure!(err.code().is_some_and(|c| c.code() == "55P03"));
    Ok(micros(start))
}

fn long_transactions(s: &Cluster, db: &mut Client, seconds: u32) -> Result<Value> {
    let mut a = s.connect("work", "builder")?;
    let mut b = s.connect("work", "builder")?;
    let mut probe = s.connect("work", "probe")?;
    let mut fast = s.connect("work", "builder")?;
    let mut left = s.connect("work", "builder")?;
    let mut right = s.connect("work", "builder")?;
    let holders = [pid(&mut a)?, pid(&mut b)?];
    let waiters = [pid(&mut left)?, pid(&mut right)?];
    for owner in [&mut a, &mut b] {
        owner.batch_execute("BEGIN ISOLATION LEVEL REPEATABLE READ")?;
        ensure!(fetch(owner, 3)? == 0);
    }
    a.batch_execute("UPDATE counters SET n=n+1000 WHERE id=1")?;
    b.batch_execute("UPDATE counters SET n=n+1000 WHERE id=2")?;
    let held = Instant::now();
    ensure!([fetch(&mut probe, 1)?, fetch(&mut probe, 2)?] == [0, 0]);
    ensure!(increment(db, 3)? == 1 && fetch(&mut probe, 3)? == 1);
    fast.batch_execute("SET lock_timeout='200ms'")?;
    let write_timeout = timeout(&mut fast, "UPDATE counters SET n=n+1 WHERE id=1")?;
    let ddl_timeout = timeout(&mut fast, "ALTER TABLE counters ADD COLUMN hold_probe int")?;
    for waiter in [&mut left, &mut right] {
        waiter.batch_execute("SET lock_timeout='135s'; SET statement_timeout='140s'")?;
    }
    let (observed, ages, finished) = thread::scope(|scope| -> Result<_> {
        let mut handles = vec![];
        for (mut w, id) in [(left, 1), (right, 2)] {
            handles.push(
                thread::Builder::new().spawn_scoped(scope, move || -> Result<_> {
                    let start = Instant::now();
                    let value = increment(&mut w, id)?;
                    Ok((value, micros(start)))
                })?,
            );
        }
        // Release both locks even if a poll, cancellation or a worker fails.
        let monitor = (|| -> Result<_> {
            let mut observed = 0;
            while held.elapsed() < Duration::from_secs(u64::from(seconds)) {
                check_cancel()?;
                let mut blocked = true;
                for i in 0..2 {
                    blocked &= db
                        .query_one(
                            "SELECT $1::int = ANY(pg_blocking_pids($2::int))",
                            &[&holders[i], &waiters[i]],
                        )?
                        .get::<_, bool>(0);
                }
                if blocked {
                    observed += 1;
                }
                thread::sleep(Duration::from_millis(100));
            }
            ensure!(observed > 0);
            let mut ages = vec![];
            for c in [&mut a, &mut b] {
                ensure!(fetch(c, 3)? == 0, "snapshot changed");
                let age:i64=c.query_one("SELECT (extract(epoch FROM clock_timestamp()-transaction_timestamp())*1000000)::bigint",&[])?.get(0);
                ensure!(age >= i64::from(seconds) * 1_000_000);
                ages.push(age);
            }
            Ok((observed, ages))
        })();
        let commit = a.batch_execute(if monitor.is_ok() {
            "COMMIT"
        } else {
            "ROLLBACK"
        });
        let rollback = b.batch_execute("ROLLBACK");
        let (observed, ages) = monitor?;
        commit?;
        rollback?;
        let mut finished = vec![];
        for h in handles {
            finished.push(h.join().map_err(|_| anyhow::anyhow!("waiter"))??);
        }
        Ok((observed, ages, finished))
    })?;
    ensure!(finished[0].0 == 1001 && finished[1].0 == 1);
    let values = [fetch(db, 1)?, fetch(db, 2)?, fetch(db, 3)?];
    ensure!(values == [1001, 1, 1], "baseline contract");
    let ddl:i64=db.query_one("SELECT count(*) FROM pg_attribute WHERE attrelid='counters'::regclass AND attname='hold_probe' AND NOT attisdropped",&[])?.get(0);
    ensure!(ddl == 0);
    Ok(
        json!({"age_us":ages,"both_blocked_polls":observed,"wait_us":[finished[0].1,finished[1].1],
        "write_timeout_us":write_timeout,"ddl_timeout_us":ddl_timeout,"timeout_sqlstate":"55P03",
        "dirty_reads":0,"snapshot_values":[0,0],"visible_value":1,"final":values,"ddl_applied":false}),
    )
}

pub fn run(args: Args, code: &mut u8) -> Result<u8> {
    *code = 4;
    let s = Cluster::stress_lab()?;
    let mut db = s.connect("work", "builder")?;
    let version = s.version(&mut db)?;
    ensure!(
        version.starts_with(&format!("{}.", args.pg)),
        "version mismatch"
    );
    let size = setup(&mut db, args.rows)?;
    s.grant("work")?;
    let (groups, touched, updates) = mixed(&s, &args, &mut db)?;
    let mut cycles = vec![];
    for _ in 0..3 {
        cycles.push(deadlock(&s, &mut db)?);
    }
    let long = long_transactions(&s, &mut db, args.hold_seconds)?;
    let row = db.query_one("SELECT count(*),sum(n),min(n) FROM counters", &[])?;
    let count: i64 = row.get(0);
    let total: i64 = row.get(1);
    ensure!(
        count == i64::from(args.rows) && total == updates + 12 + 1003 && row.get::<_, i32>(2) >= 0
    );
    drop(db);
    s.finish()?;
    println!(
        "{}",
        json!({"schema":"pgchangeproof.contention/1","runtime":"native-lab",
        "engine":env!("CARGO_PKG_VERSION"),"postgres":version,"rows":count,"table_bytes":size,
        "operations":args.operations,"hold_seconds":args.hold_seconds,"groups":groups,
        "verified_keys":touched,"committed_updates":updates,"deadlocks":cycles,
        "long":long,"final_sum":total,"cleanup":true})
    );
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hot_keys_share_a_bounded_set() {
        for i in 0..512 {
            for worker in 0..64 {
                let n = key(10_000_000, worker, i, 2);
                assert!(if i & 3 == 0 {
                    (11..=42).contains(&n)
                } else {
                    (43..=10_000_000).contains(&n)
                });
            }
        }
    }
    #[test]
    fn reserved_transaction_rows_are_never_used() {
        for i in 0..512 {
            assert!(key(100_000, 0, i, 1) > 10);
        }
    }
}
