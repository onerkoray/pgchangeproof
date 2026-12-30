//! Fixed, synthetic workload on a private cluster. No external DSN or user SQL.
use crate::{check_cancel, cluster::Cluster};
use anyhow::{Context, Result, ensure};
use postgres::{Client, SimpleQueryMessage, Statement};
use serde_json::{Value, json};
use std::{
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

const WIDTH: i32 = 16_384;
const LOOKUP: &str = "SELECT amount FROM events WHERE tenant=$1 AND slot=$2";
const INDEX: &str = "CREATE UNIQUE INDEX event_lookup ON events(tenant,slot)";

#[derive(clap::Args)]
pub struct Args {
    #[arg(long,value_parser=clap::value_parser!(u16).range(16..=18))]
    pg: u16,
    #[arg(long,default_value_t=1_000_000,value_parser=clap::value_parser!(i32).range(100_000..=2_000_000))]
    rows: i32,
    #[arg(long,value_delimiter=',',default_value="8,32,64",value_parser=clap::value_parser!(u16).range(1..=64))]
    clients: Vec<u16>,
    #[arg(long,default_value_t=5,value_parser=clap::value_parser!(u16).range(3..=7))]
    repeats: u16,
    #[arg(long,default_value_t=64,value_parser=clap::value_parser!(u16).range(32..=128))]
    queries: u16,
}

struct Reader {
    db: Client,
    query: Statement,
}
impl Reader {
    fn connect(server: &Cluster) -> Result<Self> {
        let mut db = server.connect("work", "probe")?;
        let query = db.prepare(LOOKUP)?;
        Ok(Self { db, query })
    }
    fn lookup(&mut self, n: i32) -> Result<()> {
        let got: i32 = self
            .db
            .query_one(&self.query, &[&(n / WIDTH), &(n % WIDTH)])?
            .try_get(0)?;
        ensure!(got == n % 997, "baseline contract");
        Ok(())
    }
}
fn key(rows: i32, round: u16, worker: usize, i: u16) -> i32 {
    ((i64::from(round) * 271_003 + worker as i64 * 100_003 + i64::from(i) * 7_919)
        % i64::from(rows)) as i32
}

fn plan(db: &mut Client) -> Result<Value> {
    let messages=db.simple_query("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT amount FROM events WHERE tenant=1 AND slot=77")?;
    let raw = messages
        .iter()
        .find_map(|m| match m {
            SimpleQueryMessage::Row(r) => r.get(0),
            _ => None,
        })
        .context("missing plan")?;
    let doc: Value = serde_json::from_str(raw)?;
    let node = &doc[0]["Plan"];
    ensure!(node["Actual Rows"].as_f64() == Some(1.0));
    Ok(
        json!({"node":node["Node Type"],"lookup_index":node["Index Name"]=="event_lookup",
        "filtered":node["Rows Removed by Filter"].as_u64().unwrap_or(0),
        "blocks":node["Shared Hit Blocks"].as_u64().unwrap_or(0)+node["Shared Read Blocks"].as_u64().unwrap_or(0)}),
    )
}

// A launch channel per reader avoids trapping other readers behind a failed thread.
fn measure(
    readers: &mut [Reader],
    rows: i32,
    round: u16,
    count: u16,
    mut blocker: Option<&mut Client>,
) -> Result<Value> {
    let n = readers.len();
    if blocker.is_none() {
        for (id, r) in readers.iter_mut().enumerate() {
            for k in 0..4 {
                r.lookup(key(rows, round, id, count + k))?;
            }
        }
    }
    thread::scope(|scope| -> Result<Value> {
        let (announce, ready) = mpsc::channel();
        let mut starts = Vec::new();
        let mut tasks = Vec::new();
        for (id, reader) in readers.iter_mut().enumerate() {
            let (start, go) = mpsc::channel();
            let tx = announce.clone();
            starts.push(start);
            tasks.push(thread::Builder::new().spawn_scoped(
                scope,
                move || -> Result<Vec<u64>> {
                    let mut times = Vec::with_capacity(count.into());
                    tx.send(())?;
                    go.recv_timeout(Duration::from_secs(10))?;
                    for i in 0..count {
                        check_cancel()?;
                        let t = Instant::now();
                        reader.lookup(key(rows, round, id, i))?;
                        times.push((t.elapsed().as_micros() as u64).max(1));
                    }
                    Ok(times)
                },
            )?);
        }
        drop(announce);
        for _ in 0..n {
            ready.recv_timeout(Duration::from_secs(8))?;
        }
        let begin = Instant::now();
        for start in starts {
            start.send(())?;
        }
        let mut blocked = 0_i64;
        if let Some(owner) = blocker.as_mut() {
            while blocked < n as i64 {
                check_cancel()?;
                ensure!(begin.elapsed() < Duration::from_secs(2), "startup barrier");
                blocked=owner.query_one("SELECT count(*) FROM pg_locks WHERE relation='events'::regclass AND mode='AccessShareLock' AND NOT granted",&[])?.get(0);
                thread::sleep(Duration::from_millis(2));
            }
            thread::sleep(Duration::from_millis(120));
            owner.batch_execute("ROLLBACK")?;
        }
        let mut times = Vec::with_capacity(n * count as usize);
        for task in tasks {
            times.extend(
                task.join()
                    .map_err(|_| anyhow::anyhow!("reader failed"))??,
            );
        }
        let elapsed = begin.elapsed().as_micros() as u64;
        ensure!(times.len() == n * count as usize);
        Ok(json!({"elapsed_us":elapsed,"latency_us":times,"blocked":blocked}))
    })
}

fn setup(db: &mut Client, rows: i32) -> Result<()> {
    db.batch_execute("SET statement_timeout='90s'; SET max_parallel_maintenance_workers=0;
        CREATE UNLOGGED TABLE events(tenant int NOT NULL,slot int NOT NULL,amount int NOT NULL,payload text NOT NULL)")?;
    let inserted=db.execute("INSERT INTO events SELECT n/16384,n%16384,n%997,repeat('x',64) FROM generate_series(0,$1::int-1) n",&[&rows])?;
    ensure!(inserted == rows as u64);
    db.batch_execute("CREATE INDEX event_tenant ON events(tenant); ANALYZE events")?;
    db.batch_execute(INDEX)?;
    Ok(())
}
pub fn run(args: Args, code: &mut u8) -> Result<u8> {
    ensure!(
        !args.clients.is_empty()
            && args.clients.len() <= 4
            && args.clients.windows(2).all(|v| v[0] < v[1])
    );
    *code = 4;
    let server = Cluster::stress_lab()?;
    let mut db = server.connect("work", "builder")?;
    let version = server.version(&mut db)?;
    ensure!(
        version.starts_with(&format!("{}.", args.pg)),
        "version mismatch"
    );
    setup(&mut db, args.rows)?;
    server.grant("work")?;
    let mut readers = vec![];
    let mut tiers = vec![];
    for n in args.clients {
        while readers.len() < n as usize {
            readers.push(Reader::connect(&server)?);
        }
        let mut rounds = vec![];
        for round in 0..args.repeats {
            check_cancel()?;
            let baseline_plan = plan(&mut db)?;
            let baseline = measure(&mut readers, args.rows, round, args.queries, None)?;
            let control = measure(&mut readers, args.rows, round, args.queries, None)?;
            db.batch_execute("DROP INDEX event_lookup")?;
            let loss_plan = plan(&mut db)?;
            let loss = measure(&mut readers, args.rows, round, args.queries, None)?;
            db.batch_execute(INDEX)?;
            let restored_plan = plan(&mut db)?;
            let restored = measure(&mut readers, args.rows, round, args.queries, None)?;
            rounds.push(
                json!({"baseline":baseline,"control":control,"index_loss":loss,"restored":restored,
                "plans":[baseline_plan,loss_plan,restored_plan]}),
            );
        }
        db.batch_execute("BEGIN; LOCK TABLE events IN ACCESS EXCLUSIVE MODE")?;
        let lock = measure(&mut readers, args.rows, 0, 1, Some(&mut db))?;
        for (id, reader) in readers.iter_mut().enumerate() {
            reader.lookup(key(args.rows, 0, id, 0))?;
        }
        tiers.push(json!({"clients":n,"rounds":rounds,"lock":lock}));
    }
    let total: i64 = db.query_one("SELECT count(*) FROM events", &[])?.get(0);
    ensure!(total == i64::from(args.rows));
    drop(readers);
    drop(db);
    drop(server);
    println!(
        "{}",
        json!({"schema":"pgchangeproof.stress/1","engine":env!("CARGO_PKG_VERSION"),
        "runtime":"native-lab","postgres":version,"rows":total,"queries":args.queries,
        "repeats":args.repeats,"tiers":tiers,"lock_hold_ms":120})
    );
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn workload_is_bounded_and_repeatable() {
        for worker in 0..64 {
            for i in 0..132 {
                let k = key(1_000_000, 6, worker, i);
                assert!((0..1_000_000).contains(&k));
                assert_eq!(k, (k / WIDTH) * WIDTH + k % WIDTH);
                assert_eq!(k, key(1_000_000, 6, worker, i));
            }
        }
    }
}
